# Setting up Woodshed on another computer

Woodshed was built for one laptop, and these steps have not been tried on a second one yet. Expect to spend an hour, mostly on downloads.

## What you need

- Windows 11 and an **Intel graphics chip**. The heavy steps run on it through OpenVINO. There is no version for Nvidia, AMD or Mac.
- 16 GB of memory and about 10 GB of free space.
- Python 3.11, Git and [ffmpeg](https://ffmpeg.org/), with ffmpeg on the PATH.

## 1. Python packages

From the Woodshed folder:

```powershell
py -3.11 -m venv "$HOME\.woodshed\venv"
```

```powershell
& "$HOME\.woodshed\venv\Scripts\python.exe" -m pip install -r docs/requirements.lock.txt --extra-index-url https://download.pytorch.org/whl/cpu
```

## 2. Model files

They are not in this repository, because some have no clear licence and all are large. Put them in `%USERPROFILE%\.woodshed\models`:

| File | Where it comes from |
|---|---|
| `separation/BS-Roformer-SW.ckpt` and `.yaml` | `audio-separator --download_model_only -m BS-Roformer-SW.ckpt --model_file_dir <folder>` |
| `separation/htdemucs_6s.yaml` and `5c90dfd2-34c22ccb.th` | the same command with `-m htdemucs_6s.yaml` |
| `amt/guitar-fl.pth` | the guitar-fl weights from [hf_midi_transcription](https://github.com/xavriley/hf_midi_transcription) |
| `hands/hand_landmarker.task` | [MediaPipe hand landmarker](https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task) |
| `neck/neck.xml` and `neck.bin` | `Neck-Keypoints.pt` from [Guitar-Analyzer](https://github.com/MaksymMaryniuk/Guitar-Analyzer), converted as shown below. Only needed for videos |

For the neck model, put the `.pt` file in `models/neck/src` and convert it. The script loads only known layer types, so nothing hidden in the file can run:

```powershell
& "$HOME\.woodshed\venv\Scripts\python.exe" tools/convert_neck.py "$HOME\.woodshed\models\neck\src\Neck-Keypoints.pt,neck,640,640"
```

Beat This!, lv-chordia and faster-whisper fetch their own files the first time they run.

Any other `.pt`, `.pth`, `.th` or `.ckpt` file can run code when it is opened, so only use the sources above.

## 3. Start it

Double-click `Start Woodshed.bat`. The first song is slower, because the models are converted for your graphics chip once.

Check that it works:

```powershell
& "$HOME\.woodshed\venv\Scripts\python.exe" -m pytest -q tests
```
