import json
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        response_path = Path(directory) / 'response.json'
        result = subprocess.run(
            [
                'aws', 'lambda', 'invoke',
                '--function-name', 'geodownload',
                '--region', 'us-east-2',
                '--cli-read-timeout', '960',
                '--output', 'json',
                *sys.argv[1:],
                str(response_path),
            ],
            check=True,
            stdout=subprocess.PIPE,
            text=True,
        )
        metadata = json.loads(result.stdout)
        response = response_path.read_text(encoding='utf-8')
        if metadata.get('StatusCode') != 200 or metadata.get('FunctionError'):
            raise SystemExit(f'Downloader invocation failed: {metadata}\n{response}')
        print(response)


if __name__ == '__main__':
    main()
