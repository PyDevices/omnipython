# omip package.json

```json
{
  "version": "1.2.0",
  "target": "apps/weather",
  "urls": [["main.py", "https://example.org/weather/1.2.0/main.py"]],
  "deps": [["appdev", "latest"]],
  "upstream": [["logging", "latest"]],
  "circuitpython": [["adafruit_requests", "latest"]]
}
```

Use the usual mip keys `hashes`, `urls` and `deps` to list your files and
dependencies. With omip you can also choose where the files go, which
dependencies each runtime gets, and which native build to install.

| Key | JSON type | What omip does | What stock mip does | Example |
|---|---|---|---|---|
| `version` | String | Records the installed version for `omip.versions()` and uses it when checking updates and dependency minimums. | Ignores the field. It selects the package JSON using the requested version. | `"1.2.0"` |
| `target` | String | Installs your files in this folder beside the library folder. Dependencies still go in the library folder. With `/lib`, the example goes in `/apps/weather`. With an explicit destination of `/flash`, it goes in `/flash/apps/weather` and dependencies go in `/flash/lib`. | Ignores the field. Files go under mip's install destination. | `"apps/weather"` |
| `upstream` | Array of `[package, version]` pairs | Looks up named dependencies on micropython-lib. You can also give a URL, which works on CircuitPython too. CircuitPython skips named entries. | Ignores the field. | `[["logging", "latest"]]` |
| `circuitpython` | Array of `[package, version]` pairs | Installs these dependencies from the Adafruit bundle index when you run CircuitPython. | Ignores the field. | `[["adafruit_requests", "latest"]]` |
| `micropython` | Array of `[package, version]` pairs | Installs these dependencies from the package's index when you run MicroPython. | Ignores the field. | `[["ssd1306", "latest"]]` |
| `stands_in_for` | String | Skips your files when the named module in firmware would take precedence. Use `force=True` when installing the package by name to copy it anyway. | Ignores the field. | `"pygraphics"` |
| `native` | Object mapping .mpy version strings to architecture names to arrays of `[path, short_hash]` pairs | Gives a MicroPython board the compatible native files in place of the ordinary files. ARM can use compatible older ARM builds. With no match, omip uses the ordinary files. If there are none, explicitly installing the package raises an error and installing it as a dependency skips it. | Ignores the field and uses the ordinary `hashes` and `urls` lists. | `{"6.3": {"armv7m": [["example.mpy", "a1b2c3d4"]]}}` |
| `url_hashes` | Array of `[path, SHA-256 hex digest or prefix]` pairs | Skips downloading a URL file when the local file matches its declared hash. The path must match the destination in `urls`. | Ignores the field and fetches the URL file each time. | `[["main.py", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"]]` |
| `minimums` | Object mapping dependency names to versions | Checks the version that would run for each named dependency. You still list the dependency in `deps`. | Ignores the version check and follows `deps`. | `{"appdev": "1.2.0"}` |
| `omip_deps` | Array of `[package, version]` pairs | Follows these like `deps`. The app library bundle uses this for links between its members. | Ignores the field. The bundle's `deps` list every member. | `[["applibs.ui", "0.2.2"]]` |

Use `native` and `stands_in_for` on libraries. When you set `target`,
omip uses the ordinary file lists.

In `deps` you can also give a minimum version, such as
`[["appdev", ">=1.2.0"]]`. omip looks up the latest release and checks
that the version your board would actually run meets the minimum. Stock mip
treats the second string as a version to fetch for a named package.
Use `minimums` with ordinary dependency versions when the same package JSON
also needs to work with stock mip.

An exact dependency such as `[["applibs.ui", "0.2.2"]]` takes that release,
including during an update. A matching copy frozen into firmware satisfies the
requirement without another download. Omip reports a version mismatch before
it changes files.
