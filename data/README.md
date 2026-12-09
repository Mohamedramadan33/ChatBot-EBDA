# data/ — do not commit real association files

Everything in this folder except this README is the association's internal working data:
the 68-crop survey export, the reference guide, the biocontrol and fertility files, the
certification manual and the video catalogue. They are published in a public repository
today, which is why this note exists.

## How the app should get its data

The advisor reads whatever is in `DATA_DIR` at startup (default `./data`):

```bash
export DATA_DIR=/path/to/private/ebda-data    # a private folder, a mounted secret, or a synced private sheet
python3 -m uvicorn python_backend.main:app
```

Keep the files outside the repository, in one of these:

* a private Google Sheet synced at runtime (`POST /api/google-sheets/sync`),
* a private storage bucket mounted into the container,
* a secrets volume on the host.

## If you want a public demo

Use synthetic or heavily reduced sample data only, in a separate repository, with no
real farmer records, no real crop database and no internal documents.

## The check

`python_backend/scripts/check_no_private_data.py` fails the commit when a data file,
`.env`, credential file or API-key-shaped string is tracked by git:

```bash
python3 python_backend/scripts/check_no_private_data.py
ln -sf ../../python_backend/scripts/check_no_private_data.py .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
```
