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
| `hashes` | Array of `[destination, hash]` string pairs. Each file comes from `<index>/file/<first two hash characters>/<hash>`, where `<index>` is the package's index (or the first index in the search list for a URL-fetched JSON). The hash is a lowercase SHA-256 hex digest or prefix; an existing matching file is not downloaded again. |
| `urls` | Array of `[destination, URL]` string pairs. For a package JSON fetched by URL, a relative URL is resolved against the JSON's folder, or the `url_base` passed to `install`. URL files are downloaded again unless `url_hashes` supplies a matching hash. |
| `deps` | Array of `[package, version]` string pairs. For an indexed package, named dependencies are looked up on that same index; for a package JSON fetched by URL, they are searched across the active indexes in order (by default OmniPython, then Adafruit's bundle on CircuitPython, then micropython-lib, or only `index=` if given). URLs are fetched directly. `latest` selects the latest release. A named dependency can also specify an exact release or a minimum such as `>=1.2.0`; see below. Stock `mip` treats `>=1.2.0` as a literal version string and fails to fetch it. |

`omip` also reads these fields. Stock mip ignores them.

| Key | Type and behavior |
|---|---|
| `version` | String recorded for `omip.versions()` and dependency checks. If absent or empty, omip uses the requested version, or an empty string when none was requested. |
| `target` | String naming the package's own destination. An absolute path is used as written. A relative path sits beside a destination named `lib`, or inside any other destination. For example, `apps/weather` goes to `/apps/weather` with destination `/lib`, or `/flash/apps/weather` with `/flash`; dependencies go to `/lib` or `/flash/lib` respectively. |
| `upstream` | Array of `[package, version]` string pairs fetched from the micropython-lib index. On CircuitPython, named entries are skipped, including from `deps` when a name is listed in both; URL entries are still fetched. Stock mip ignores this field, so a GitHub `package.json` lists a micropython-lib package in `deps` as well. |
| `circuitpython` | Array of `[package, version]` string pairs fetched from the Adafruit bundle index on CircuitPython. Ignored on other runtimes. |
| `micropython` | Array of `[package, version]` string pairs fetched on MicroPython using the same index lookup rules as `deps` (or directly for URLs). Ignored on other runtimes. |
| `desktop_only` | Boolean. When true, omip requires a desktop or browser runtime, including the Unix and WebAssembly MicroPython ports. `force=True` allows these packages in the install on a microcontroller. |
| `requires` | Array of firmware module names or `module.attribute` strings. On MicroPython and CircuitPython, omip refuses the named package when it needs a missing feature. A dependency that needs a missing feature is skipped with a message. Use `force=True` to install packages with missing features. |
| `exec_heap` | Positive integer in bytes. On ESP32 MicroPython, omip warns when the largest free executable block is smaller. The install proceeds. |
| `stands_in_for` | Module name string. If that module is built in, or frozen and ahead of the destination on the import path, omip skips this package's files. `force=True` when installing the package itself overrides the skip. |
| `native` | Legacy native metadata. Omip does not select these files because it does not identify their object representation. Ordinary file lists and the native-only skip or error behavior still apply. |
| `native_v2` | Object mapping `.mpy` versions to architecture names, then object representations (`A`, `B`, `C`, `D`), then arrays of `[destination, hash]` pairs. On MicroPython omip selects a build only when its version, architecture and known representation match; ARM architectures can use compatible older ARM builds. The selected files replace both ordinary file lists. Without a match, omip uses those lists; if both are empty, a direct install raises an error and a dependency is skipped. The representation probe recognizes MicroPython v1.29.0 and the checked v1.30.0 preview builds at commits `ced2dfa37c` and `2c0bd59892`. Unrecognized builds use the fallback. |
| `url_hashes` | Array of `[destination, hash]` string pairs, where the hash is a lowercase SHA-256 hex digest or prefix and the destination matches an entry in `urls`. An existing file with a matching digest is not downloaded again. |

A package with `target` uses its ordinary file lists and bypasses `native`, `native_v2` and
`stands_in_for` selection. Dependency lists default to empty. Their version
strings can be `latest` or a release; minimum and exact-release enforcement
below applies to `deps` only.

For a `deps` minimum, omip fetches the latest release and checks that the copy
which would run meets the minimum before changing files. Stock `mip` treats a
`>=` string as a literal version name, so packages that use minimums need
`omip`. Versions can contain numeric release components, `a`, `b`, or `rc`
pre-releases, `.devN`, and `.postN`. For an exact version of a named
dependency, omip requests that release, checks for conflicting pins or an
incompatible frozen copy (a matching frozen copy satisfies the exact version
without a download), and holds that pin during `omip.update`.

An example using `stands_in_for`, `native_v2`, `url_hashes`, and a minimum
dependency:

```json
{
  "version": "1.2.0",
  "stands_in_for": "mycodec",
  "urls": [["mycodec.py", "https://example.org/mycodec.py"]],
  "url_hashes": [["mycodec.py", "e3b0c44298fc1c14"]],
  "native_v2": {
    "6.3": {
      "xtensawin": {"A": [["mycodec.mpy", "9f86d081884c7d65"]]},
      "rv32imc": {"A": [["mycodec.mpy", "4b227777d4dd1fc6"]]}
    }
  },
  "deps": [["helper", ">=1.0.0"]]
}
```
