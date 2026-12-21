# omip package.json

A package JSON lists files and dependencies for `omip.install`. For example,
this complete package installs one file from a URL:

```json
{
  "version": "1.0.0",
  "urls": [["hello.py", "https://example.org/hello.py"]]
}
```

All fields below are optional. An absent file or dependency list is empty.
An empty package can be used to group dependencies.

| Key | Type and behavior |
|---|---|
| `hashes` | Array of `[destination, hash]` string pairs. Each file comes from `<index>/file/<first two hash characters>/<hash>`. The hash is a lowercase SHA-256 hex digest or prefix; an existing matching file is not downloaded again. |
| `urls` | Array of `[destination, URL]` string pairs. For a package JSON fetched by URL, a relative URL is resolved against the JSON's folder, or the `url_base` passed to `install`. URL files are downloaded again unless `url_hashes` supplies a matching hash. |
| `deps` | Array of `[package, version]` string pairs. Named packages are looked up on the same index as the package; URLs are fetched directly. `latest` selects the latest release. A named dependency can also specify an exact release or a minimum such as `>=1.2.0`; see below. |

`omip` also reads these fields. Stock mip ignores them.

| Key | Type and behavior |
|---|---|
| `version` | String recorded for `omip.versions()` and dependency checks. If absent or empty, omip uses the requested version, or an empty string when none was requested. |
| `target` | String naming the package's own destination. An absolute path is used as written. A relative path sits beside a destination named `lib`, or inside any other destination. For example, `apps/weather` goes to `/apps/weather` with destination `/lib`, or `/flash/apps/weather` with `/flash`; dependencies go to `/lib` or `/flash/lib` respectively. |
| `upstream` | Array of `[package, version]` string pairs fetched from the micropython-lib index. On CircuitPython, named entries are skipped; URL entries are still fetched. |
| `circuitpython` | Array of `[package, version]` string pairs fetched from the Adafruit bundle index on CircuitPython. Ignored on other runtimes. |
| `micropython` | Array of `[package, version]` string pairs fetched on MicroPython from the package's index, or directly for URLs. Ignored on other runtimes. |
| `stands_in_for` | Module name string. If that module is built in, or frozen and ahead of the destination on the import path, omip skips this package's files. `force=True` when installing the package itself overrides the skip. |
| `native` | Object mapping `.mpy` version strings, such as `6.3`, to architecture names, each mapping to an array of `[destination, hash]` pairs like `hashes`. On MicroPython omip selects the matching architecture and `.mpy` version; ARM architectures can use compatible older ARM builds. The selected files replace both ordinary file lists. Without a match, omip uses those lists; if both are empty, a direct install raises an error and a dependency is skipped. |
| `url_hashes` | Array of `[destination, hash]` string pairs, where the hash is a lowercase SHA-256 hex digest or prefix and the destination matches an entry in `urls`. An existing file with a matching digest is not downloaded again. |

A package with `target` uses its ordinary file lists and bypasses `native` and
`stands_in_for` selection. Dependency lists default to empty. Their version
strings can be `latest` or a release; minimum and exact-release enforcement
below applies to `deps` only.

For a `deps` minimum, omip fetches the latest release and checks that the copy
which would run meets the minimum before changing files. Versions can contain
numeric release components, `a`, `b`, or `rc` pre-releases, `.devN`, and
`.postN`. For an exact version of a named dependency, omip requests that
release and checks for conflicting pins or an incompatible frozen copy.
