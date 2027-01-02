# SFTP and File connectors

"Measured" below means Mule 4.9.22 with SFTP connector 2.7.6, against a local Apache SSHD 2.20.1 server, with every result repeated with SFTP connector 2.0.7. The probe `sftp` repeats it. Behaviour that depends on the server, such as how it renames a file, can differ on your server: test the flow against it. Defaults marked "read from the connector" come from the classes of SFTP connector 2.7.6. SFTP connector 1.x is not covered.

Notes in other references also apply here:

- A polling listener (`sftp:listener`, `file:listener`) needs its own `<scheduling-strategy>` ([flows-and-properties.md](flows-and-properties.md)).
- A `<non-repeatable-stream/>` payload can be read once ([flows-and-properties.md](flows-and-properties.md)).
- Where a listener's watermark is kept, and how schedules behave in a cluster and on CloudHub 2.0 replicas: [transactions-and-restarts.md](transactions-and-restarts.md) and [object-store-and-batch.md](object-store-and-batch.md).

## Listener post actions

Decide what happens to each file after the flow, and test it with the listener running (`munit:enable-flow-sources`).

- **Without a post action the same file comes back on every poll.** Measured: with no `autoDelete`, `moveToDirectory`, `renameTo` or watermark, a listener that polled every 200 ms received the same file again on every poll, 15 times in 3 seconds in one run. Set `autoDelete="true"` or a `moveToDirectory` outside the listened folder, or delete or move the file in the flow.
- **`renameTo` alone brings the file back, unless a matcher leaves the new name out.** Measured: a listener with only `renameTo` renamed the file inside the listened folder, and the next poll received it under its new name. With a `matcher` for `*.txt` and a new name that ends in `.txt.done`, the file was received once. Otherwise use `renameTo` together with `moveToDirectory`.
- **`watermarkEnabled="true"` can skip files.** It compares the modified time of each file with the newest one seen. Measured: a file that arrived later with a modified time one hour back was never received, and a file whose flow failed was received once and not again. Use it only when senders do not keep old modified times, and handle failed files in the flow.
- **`moveToDirectory` inside the listened folder brings the file back.** `recursive` is `true` by default (read from the connector). Measured: with `directory="in"` and `moveToDirectory="in/done"`, the listener received the moved file from `in/done` again and again. Move files to a folder outside the listened one, or set `recursive="false"` (measured: the moved file was then not received again).
- **A post action also runs when the flow fails.** `applyPostActionWhenFailed` is `true` by default (read from the connector). Measured: with `autoDelete="true"`, a flow that raised an error received the file once, and the file was deleted, so it was not processed and is gone. To keep a failed file, set `applyPostActionWhenFailed="false"`, let the error leave the flow (`on-error-propagate`), and move the file to an error folder in that handler. The setting counts only when the flow fails. Measured with `autoDelete="true"`: after `on-error-propagate` the file stayed, but after a flow-level `on-error-continue` the flow counted as successful and the file was deleted. With the setting alone, the failed file stays in the listened folder and fails again on every poll (measured).
- **A move onto a name that is already taken fails, and the file stays.** Measured: with `moveToDirectory="done"` and `done/f.txt` already there, the move failed, `in/f.txt` stayed, and the listener received it again on every poll. Make the target name unique, for example with `renameTo` and a timestamp, or set `overwrite="true"` when replacing the old file is right (measured on the listener and on `sftp:move`).
- **The folder must exist when the listener starts.** In the probe, a test that started a listener on a folder that did not exist ended with "Path '/l1' doesn't exist".
- **Files that are still being written.** The listener, `sftp:read` and `sftp:list` have `timeBetweenSizeCheck` and `timeBetweenSizeCheckUnit` (read from the connector). Per the documentation there is no check without them, so a file that is still being written can be read; with them, the connector compares the size twice and reads the file when it did not change. Not measured.

## Operations

**Paths.** A relative path is read from the connection's `workingDir`; an absolute path from the server root. Measured: with `workingDir="/work"`, `r.txt` and `/work/r.txt` read the same file. `workingDir` is not a border: with a `file:config`, a `file:write` to `../up.txt` wrote the file next to the folder (measured on Mule Kernel 4.9.22 with File connector 1.5.8). So check a file name that comes from a message, for example against `^[A-Za-z0-9._-]+$` and without `..`, before you use it.

**Writing.**

- `sftp:write` replaces an existing file: `mode` is `OVERWRITE` by default. `mode="APPEND"` adds to the end.
- `mode="CREATE_NEW"` fails with `SFTP:FILE_ALREADY_EXISTS` when the file exists.
- `createParentDirectories` is `true` by default. With `false`, a write into a folder that does not exist failed with `SFTP:ILLEGAL_PATH`.
- `lock="true"` takes a lock inside the Mule runtime on the file's path (read from the connector: a lock from Mule's lock factory). The SFTP server knows nothing about it, so it does not stop another system from writing the same file.

**Moving.**

- `sftp:move` moves `sourcePath` into the folder `targetPath`: give a folder there, not a file name. `renameTo` sets a new file name. `overwrite` is `false` by default.
- A move onto a name that exists failed with `SFTP:FILE_ALREADY_EXISTS`, with the description `'/e/m.txt' cannot be renamed because '/e/t/m.txt' already exists`.
- With `overwrite="true"` it replaced the old file.
- A move into a folder that did not exist created the folder.

**Reading.**

- A `.txt` file was read as `text/plain`.
- A file with an extension the runtime does not know, such as `.dat`, was read as `application/octet-stream`. Set `outputMimeType`, such as `application/json`, when a script reads its fields. Measured: with `outputMimeType="application/json"`, `payload.id` gave the value.
- **Read the content before you delete or move the file.** The payload of `sftp:read` is a stream that is read later, when a processor uses it. Measured: `sftp:read`, then `sftp:delete` or `sftp:move` of the same file, then `payload as String`, failed with `MULE:EXPRESSION` ("File on path ... was read but does not exist anymore"). Consume the stream first, by transforming it or by saving the value you need in a variable, and then delete or move the file.

**Listing.**

- **`sftp:list` gives paths, not content.** The payload of each entry is the file's path, such as `/in/a.txt`. Folders are entries too. Measured: a folder with `a.txt`, `b.dat` and the folder `sub` gave three entries.
- `recursive="true"` also listed the files inside `sub`.
- To process each file, loop over the entries with `foreach`. Inside `foreach`, `attributes` are the entry's attributes: skip folders (`attributes.directory`) and call `sftp:read` with `attributes.path`. In a DataWeave script before the loop, each entry is a message: read `$.attributes.path`.
- The attributes of an entry, and those of `sftp:read` and `sftp:listener`: `path`, `fileName`, `timestamp` (the time of the last change, a DateTime), `size`, `directory`, `regularFile`, `symbolicLink` and, in 2.7.6, `permissions`. There is no `lastModifiedTime` (measured: null).

## Error types

| Case (measured) | Error type |
|---|---|
| read, list or delete of a path that does not exist | `SFTP:ILLEGAL_PATH` |
| write into a missing folder with `createParentDirectories="false"` | `SFTP:ILLEGAL_PATH` |
| `mode="CREATE_NEW"` onto an existing file, a move onto a taken name | `SFTP:FILE_ALREADY_EXISTS` |
| wrong password | `SFTP:INVALID_CREDENTIALS` |

The connector also defines `SFTP:CONNECTIVITY`, `SFTP:CONNECTION_TIMEOUT`, `SFTP:CANNOT_REACH`, `SFTP:UNKNOWN_HOST`, `SFTP:ACCESS_DENIED`, `SFTP:FILE_LOCK` and others (read from the connector, not measured). `error.description` held a message in every measured case, such as `Path '/e/nope.txt' doesn't exist`.

## Connection

- **Set `workingDir` on `sftp:connection`**, to your base folder or to `"/"` when you use absolute paths and the user may read `/`. Without it the connector asks the server with the command `pwd`, and a server that offers only SFTP may not answer it. Measured: against a server that gave no answer to the command, the first operation of a connection took 30 seconds with 2.7.6, and every operation failed with `SFTP:ILLEGAL_PATH` after 30 seconds with 2.4.4. With `workingDir` the connector did not send the command, and the operation took less than 0.2 seconds.
- **Set the response timeout for CloudHub.** The default is 30 seconds, and the documentation asks for at least 120 seconds there (not measured).
- **Use SFTP connector 2.8.1 or later for a listener.** Older versions keep a connection after each failed read of a file until the application restarts (release notes; the measurements on this page were made with older versions).
- Keep the password, the private key (`identityFile`) and its `passphrase` out of the repository: use secure or secret-manager properties, as the `mule-project` skill describes.
- Without `knownHostsFile` the server's host key is not checked. Measured: the probe connected to a server whose key the connector had never seen. Set `knownHostsFile` when the specification or the team gives the key or the file. Otherwise do not invent a path or a property for it, because the application then cannot connect: name the missing check in your report. Measured with SFTP connector 2.7.6 only, outside the probe: with a `knownHostsFile` that held only another server's key, the connection failed with `SFTP:CANNOT_REACH`, "Server key did not validate".

## Testing flows that use files

In MUnit tests of an application, mock the SFTP operations with `mock-when`, matched as the `mule-munit` skill says (on `doc:name` by default, not on a path, which is usually an expression), and set the payload and attributes the flow reads, such as `attributes.path`. The local SFTP server of the `sftp` probe is for measuring the connector, not for application tests. To check a listener's post action, start the listener with `munit:enable-flow-sources` against a test server that the team provides, and wait for the result instead of a fixed time where you can.

## File connector

The File connector has the same listener settings for a local or mounted folder, except the watermark: `file:listener` takes `watermarkMode` (`DISABLED`, `MODIFIED_TIMESTAMP` or `CREATED_TIMESTAMP`) and has no `watermarkEnabled` (schema of File 1.5.7). The notes above were measured with SFTP 2.x only. Do not assume that `file:list`, or `sftp:list` of SFTP connector 1.x, also gives paths instead of content: check what it returns. The `file:read` stream note in [flows-and-properties.md](flows-and-properties.md) was measured with File connector 1.5.7. Measure a File behaviour your flow depends on before you rely on it.
