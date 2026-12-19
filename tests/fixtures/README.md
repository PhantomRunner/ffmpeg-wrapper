The single synthetic GPMD packet in `telemetry.mov` lets the integration test run
on FFmpeg builds without the `setts` bitstream filter. To regenerate it in a fresh
directory using a newer FFmpeg, run the following Python snippet.

```python
import subprocess

subprocess.run([
    'ffmpeg', '-f', 'data', '-i', 'pipe:0', '-map', '0:0', '-c', 'copy', '-tag:d', 'gpmd',
    '-bsf:d', 'setts=pts=0:dts=0:duration=90000:time_base=1/90000', '-n', 'telemetry.mov',
], input=bytes.fromhex('54 45 4c 4d 4c 04 00 01 00 00 00 05'), check=True)
```
