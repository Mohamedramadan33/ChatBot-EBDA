# Demo records for the two association-level domains

The association's crop files cover the growing itself and the diseases. Its own services and
its guidance (what a farmer does when a disease hits) are separate records, and until the
association's real files arrive this folder stands in for them.

Everything here is **synthetic**: fees, dates and durations are written as
`[قيمة تجريبية]` / `[sample value]`, and every file says so in its first line. Every answer
already carries the demo label, so a member is never told these numbers are real.

How it is used:

* on start-up, `python_backend/demo_data.py` copies these files into `DATA_DIR` **only when
  `DATA_DIR` holds no real file** (a file whose name does not start with `demo_`);
* `DEMO_DATA=0` switches that off;
* once the association's real services and guidance files are in `DATA_DIR`, the seeding is
  skipped, and the `demo_*` copies can be deleted from `DATA_DIR`.

Dropping the association's files in `data/` is the whole migration: nothing in the code
names a file, and the chunker picks the axis up from each heading.
