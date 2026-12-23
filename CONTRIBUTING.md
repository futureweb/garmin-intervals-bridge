# Contributing

Thanks for helping. Three things keep this project trustworthy:

1. **No personal data, ever.** No FIT files, Garmin responses, wellness
   JSON, tokens or API keys in issues, pull requests or test fixtures.
   Tests use synthetic data only (see `tests/`, e.g. `build_fit()`).
2. **Dry run stays the default.** Anything that writes to Intervals must sit
   behind `--apply`. The rules that do not change:
   - never overwrite a value that may be real data (a non-null wellness value,
     a field the athlete set), and respect locked days;
   - never touch training load;
   - never delete anything – with two opt-in exceptions, both in Intervals: swap mode
     with the `upload` method deletes the filtered copy Garmin's import created, after
     the original has been uploaded and the athlete's values carried over; and
     `BRIDGE_VIRTUAL_MERGE_DELETE` a virtual ride whose route has been merged;
   - nothing on Garmin Connect is changed – with one opt-in exception: the
     corrected distance, speed and elevation of a merged virtual ride
     (`BRIDGE_VIRTUAL_MERGE_GARMIN`); otherwise the bridge only reads there,
     politely (pause, back off, never invent a metric the device did not record).
3. **Verify API shapes against the real thing**, not against assumptions.
   If you add a field or stream mapping, say in the PR which live response
   or chart definition you checked it against.

Workflow: `pip install -e '.[dev]'`, then `ruff check src tests && pytest -q`
must pass. Keep commits focused and explain the *why* in the message.

Releasing: the version in `pyproject.toml` and `src/garmin_intervals_bridge/__init__.py`,
an entry in `CHANGELOG.md`, then the GitHub release (it publishes to PyPI and builds
the image). The Home Assistant app – `home-assistant/config.yaml` and the `FROM` line
of its `Dockerfile` – follows in a commit of its own once the image of that version is
on Docker Hub: Home Assistant builds the app from that image, and an app version without
its image fails to update.

Found a security problem? Use GitHub's private vulnerability reporting on
this repository rather than a public issue.
