import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from scripts import invoke_download


class InvokeDownloadTests(unittest.TestCase):
    def invoke(self, metadata, response):
        def run(command, **kwargs):
            Path(command[-1]).write_text(response, encoding='utf-8')
            self.assertIn('--cli-read-timeout', command)
            self.assertIn('--profile', command)
            self.assertTrue(kwargs['check'])
            return subprocess.CompletedProcess(command, 0, stdout=json.dumps(metadata))

        with mock.patch.object(sys, 'argv', ['invoke_download.py', '--profile', 'geo']), \
             mock.patch.object(invoke_download.subprocess, 'run', side_effect=run), \
             mock.patch('builtins.print') as output:
            invoke_download.main()
            return output

    def test_success(self):
        output = self.invoke({'StatusCode': 200}, '{"statusCode": 200}')
        output.assert_called_once_with('{"statusCode": 200}')

    def test_lambda_error_fails_even_with_http_200(self):
        with self.assertRaisesRegex(SystemExit, 'regional deployment failed'):
            self.invoke({'StatusCode': 200, 'FunctionError': 'Unhandled'},
                        'regional deployment failed')

    def test_non_success_status_fails(self):
        with self.assertRaisesRegex(SystemExit, 'Downloader invocation failed'):
            self.invoke({'StatusCode': 202}, '{}')

    def test_cli_failure_propagates(self):
        with mock.patch.object(invoke_download.subprocess, 'run',
                               side_effect=subprocess.CalledProcessError(1, 'aws')):
            with self.assertRaises(subprocess.CalledProcessError):
                invoke_download.main()


if __name__ == '__main__':
    unittest.main()
