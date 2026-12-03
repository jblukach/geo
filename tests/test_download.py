import io
import json
import os
import sys
import tarfile
import tempfile
import types
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request

with mock.patch.dict(sys.modules, {'boto3': types.ModuleType('boto3')}):
    from download import download


class DownloadTests(unittest.TestCase):
    def test_redirect_keeps_head_and_only_sends_credentials_to_same_origin(self):
        handler = download._RedirectHandler()
        request = Request('https://download.maxmind.com/start',
                          headers={'Authorization': 'Basic secret'}, method='HEAD')

        same_origin = handler.redirect_request(
            request, None, 302, 'Found', {}, 'https://download.maxmind.com/next'
        )
        self.assertEqual(same_origin.get_method(), 'HEAD')
        self.assertEqual(same_origin.get_header('Authorization'), 'Basic secret')

        other_origin = handler.redirect_request(
            request, None, 302, 'Found', {}, 'https://storage.example.com/archive'
        )
        self.assertEqual(other_origin.get_method(), 'HEAD')
        self.assertIsNone(other_origin.get_header('Authorization'))

        downgrade = handler.redirect_request(
            request, None, 302, 'Found', {}, 'http://download.maxmind.com/next'
        )
        self.assertIsNone(downgrade.get_header('Authorization'))

    def test_archive_download_and_missing_database(self):
        def archive(name):
            output = io.BytesIO()
            with tarfile.open(fileobj=output, mode='w:gz') as tar:
                data = b'database content'
                member = tarfile.TarInfo(name)
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))
            return output.getvalue()

        request = Request('https://download.maxmind.com/archive')
        opener = mock.Mock()
        with tempfile.TemporaryDirectory() as directory:
            archive_path = os.path.join(directory, 'archive.tar.gz')
            output_path = os.path.join(directory, 'database.mmdb')
            opener.open.return_value = io.BytesIO(archive('nested/database.mmdb'))
            download._download_mmdb_archive(opener, request, archive_path, output_path)
            with open(output_path, 'rb') as result:
                self.assertEqual(result.read(), b'database content')
            opener.open.assert_called_with(request, timeout=300)

            opener.open.return_value = io.BytesIO(archive('nested/readme.txt'))
            with self.assertRaisesRegex(RuntimeError, 'MMDB file not found'):
                download._download_mmdb_archive(opener, request, archive_path, output_path)

            opener.open.side_effect = HTTPError(request.full_url, 403, 'Forbidden', {}, io.BytesIO())
            with self.assertRaises(HTTPError) as error:
                download._download_mmdb_archive(opener, request, archive_path, output_path)
            error.exception.close()

    def test_handler_downloads_only_new_databases(self):
        env = {
            'SECRET_MGR_ARN': 'secret', 'SSM_PARAMETER_ASN': 'asn',
            'SSM_PARAMETER_CITY': 'city', 'S3_STAGED': 'staged',
            'S3_USE1': 'use1', 'S3_USE2': 'use2', 'S3_USW2': 'usw2',
            'LAMBDA_FUNCTION_USE1': 'function1', 'LAMBDA_FUNCTION_USE2': 'function2',
            'LAMBDA_FUNCTION_USW2': 'function3',
        }
        secret, ssm, s3, function = (mock.Mock() for _ in range(4))
        secret.get_secret_value.return_value = {'SecretString': json.dumps({'api': 'id', 'key': 'key'})}
        ssm.get_parameter.side_effect = lambda Name, **kwargs: {
            'Parameter': {'Value': 'old' if Name == 'city' else '2026-01-01T00:00:00Z'}
        }
        function.get_function_configuration.return_value = {
            'LastUpdateStatus': 'Successful', 'CodeSha256': 'digest'
        }
        clients = {'secretsmanager': secret, 'ssm': ssm, 's3': s3, 'lambda': function}
        boto3 = mock.Mock()
        boto3.client.side_effect = lambda name, **kwargs: clients[name]
        opener = mock.Mock()
        response = mock.MagicMock()
        response.__enter__.return_value.headers = {'last-modified': 'Thu, 01 Jan 2026 00:00:00 GMT'}
        opener.open.return_value = response
        digest = mock.Mock()
        digest.digest.return_value = b'digest'

        with mock.patch.dict(os.environ, env), \
             mock.patch.object(download, 'boto3', boto3), \
             mock.patch.object(download, 'build_opener', return_value=opener), \
             mock.patch.object(download, '_download_mmdb_archive') as archive_download, \
             mock.patch('builtins.open', mock.mock_open(read_data=b'zip')), \
             mock.patch.object(download.os.path, 'getsize', return_value=1), \
             mock.patch.object(download.zipfile, 'ZipFile'), \
             mock.patch.object(download.hashlib, 'sha256', return_value=digest), \
             mock.patch.object(download.base64, 'b64encode', side_effect=[b'credentials', b'digest']):
            download.handler({}, None)

        self.assertEqual(archive_download.call_count, 1)
        self.assertIn('GeoLite2-City', archive_download.call_args.kwargs['request'].full_url)
        copied_keys = [call.args[1] for call in s3.download_fileobj.call_args_list]
        self.assertEqual(copied_keys, ['GeoLite2-ASN.mmdb', 'search.py'])
        ssm.put_parameter.assert_called_once_with(
            Name='city', Value='2026-01-01T00:00:00Z', Type='String', Overwrite=True
        )


if __name__ == '__main__':
    unittest.main()
