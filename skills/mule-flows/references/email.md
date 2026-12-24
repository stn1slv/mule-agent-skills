# Email

Measured with Email connector 1.8.0 on Mule 4.9.22 and 4.9.24 against a local GreenMail 2.1.11 server (probe `email`), unless a line says otherwise. Other mail servers were not measured.

## Read a mailbox

```xml
<email:list-imap config-ref="imap" mailboxFolder="INBOX"/>
<foreach>
  <try>
    <set-variable variableName="mailId" value="#[attributes.id]"/>
    <set-variable variableName="mail" value="#[output application/java --- {
        subject: attributes.subject,
        receivedAt: attributes.receivedDate ++ (java!java::lang::String::valueOf(java!java::time::ZoneId::systemDefault()) as TimeZone),
        files: (payload.attachments default {}) pluck {name: $$ as String, content: $.^raw as Binary}
      }]"/>
    <flow-ref name="handle-mail"/>
    <email:move-to-folder config-ref="imap" sourceFolder="INBOX" targetFolder="Done" emailId="#[vars.mailId]"/>
    <error-handler>
      <on-error-continue>
        <logger level="ERROR" message="#['Mail ' ++ vars.mailId ++ ' stays in the inbox: ' ++ (error.description default '')]"/>
      </on-error-continue>
    </error-handler>
  </try>
</foreach>
```

- **Inside `foreach`, the fields of a mail stand in `attributes`**, and `payload` holds `body` and `attachments`. `payload.attributes` is null there. In DataWeave over the list, read `item.attributes` and `item.payload` (see [loops-parallel-and-duplicates.md](loops-parallel-and-duplicates.md)).
- **Attachments are read from the server only when a step uses them, and only while the list is being read.** After `sizeOf(payload)` before the loop, or after the loop, reading an attachment failed with `MULE:EXPRESSION` ("Exception found while consuming stream", `FolderClosedIOException`). `isEmpty(payload)` before the loop did no harm. Read each attachment inside the loop, or copy the content first with `payload map` and `$.^raw as Binary`.
- **After `email:move-to-folder`, an attachment that was not read yet is lost to the flow** (the same error). Read what you need, then move the mail.
- **`receivedDate` and `sentDate` are a `LocalDateTime` in the time zone of the JVM**, although `describe` says datetime. `as DateTime` reads them as UTC: in the zone of Tokyo the result was 9 hours wrong, without an error. Add the zone of the JVM as in the example, and convert after that with `>> "Europe/Oslo"` or `>> "UTC"`.
- **An attachment arrives parsed by its content type.** This is what the script gets:

| Content type of the attachment | Value |
|---|---|
| `text/csv` | an array, read with a comma as the separator: `id;n` became one column. `as String` fails with "Cannot coerce Array to String" |
| `application/json`, `application/xml` | an object |
| `application/vnd.ms-excel`, which some mail programs send for a `.csv` file | Binary: `as String` works |
| `text/plain` | a String |

  `.^raw` gives the bytes for every type. For a CSV file, use `read(file.^raw, "application/csv", {separator: ";"})`, and choose files by name, not by content type.
- `attributes.fromAddresses` is a list and holds the display name: `"Lab, A" <Lab@example.com>`. Take the address out of the angle brackets and compare it in lower case.
- Names in `attributes.headers` are case-sensitive: `'Message-ID'` was found, `'message-id'` gave null. When several senders write to the mailbox, compare the names in lower case.
- `attributes.subject` is null for a mail without a subject. A mail with a text and an HTML version has both in `payload.body`, one after the other. Two attachments of the same name get different names (`c.txt`, `c_1.txt`). A name in the encoded form `=?UTF-8?B?...?=` stays encoded.
- **Not every file is in `attachments`.** A mail that is one CSV file, without other parts, has no attachments: the file is `payload.body`, parsed as in the table, and its name stands only in the headers `Content-Disposition` or `Content-Type`. A file in a multipart inside another multipart was not there under its name either. Log a mail without the expected file, do not drop it.
- The newest mail comes first, so `limit="2"` gives the two newest. An empty folder gives an empty list.
- Reading marks the mails as read. With the connection property `mail.imap.peek` = `true` they stayed unread. `<email:imap-matcher seen="EXCLUDE"/>` takes only unread mails; without it, `email:list-imap` returns all.
- `email:move-to-folder` needs an existing folder (`EMAIL:ACCESSING_FOLDER`), or `createTargetFolder="true"`. `email:delete` removed the mail at once.
- `port` of `email:imap-connection` is 993 by default (schema), the port of IMAP over TLS, although this connection uses no TLS. Set the port, and use `email:imaps-connection` for TLS.

A mock of `email:list-imap` that returns plain objects hides the first point: the mocking reference of the `mule-munit` skill shows a mock that returns messages. Give the mocked `receivedDate` as a local date-time without a zone.

## `email:listener-imap`

| Listener (connector 1.8.0) | Which mails start the flow |
|---|---|
| without `email:imap-matcher` | **only unread mails.** A mail that somebody has opened never starts the flow |
| with `<email:imap-matcher/>` | read and unread mails, each once |
| with `<email:imap-matcher/>` and `watermarkEnabled="false"` | every mail again on each poll, until the flow moves or deletes it |

- **Connectors 1.7.5 and 1.7.7 behave differently:** without `email:imap-matcher` they behaved as with `<email:imap-matcher/>`, so read mails started the flow too. An update to 1.8.0 changes which mails arrive. Write `<email:imap-matcher seen="INCLUDE"/>` or `seen="EXCLUDE"` to make the choice visible. The other statements of this page also held with 1.7.5.
- **A failing flow does not get the mail again**, unless `watermarkEnabled="false"` stands together with a matcher. Measured over 4 seconds with a poll every 0.3 seconds: the flow ran once, and the mail stayed in the folder, marked as read. So store or forward what failed in the error handler, or use a scheduler with `email:list-imap`, where a mail that was not moved comes again.
- **`deleteAfterRetrieve="true"` deleted the mail also when the flow failed**, so the mail is lost.
- `attributes.id` is there for `email:move-to-folder`, although `describe` does not list it for the listener.

## Send

```xml
<ee:transform>
  <ee:variables>
    <ee:set-variable variableName="report"><![CDATA[%dw 2.0
output text/csv separator=";"
---
vars.rows]]></ee:set-variable>
  </ee:variables>
</ee:transform>
<email:send config-ref="smtp" subject="Daily report" toAddresses="#[vars.to splitBy ',']" ccAddresses="#[vars.cc default []]">
  <email:headers>#[{"Auto-Submitted": "auto-generated"}]</email:headers>
  <email:body contentType="text/plain">
    <email:content>#["The report is attached."]</email:content>
  </email:body>
  <email:attachments>#[{"report.csv": vars.report}]</email:attachments>
</email:send>
```

- **Recipients are a list:** `toAddresses="#[['a@example.com', 'b@example.com']]"`. A text with commas fails with `MULE:EXPRESSION`: use `#[p('mail.to') splitBy ',']`. An address without `#[...]` fails with `MULE:UNKNOWN` ("is not defined in the Mule Registry").
- An empty list is allowed for `ccAddresses`.
- Without `email:body`, the payload is the body. The payload stays the same after the call.
- Set `from` in `email:smtp-config` or `fromAddress`. Without both, the sender was the system user at the IP address of the machine (measured outside the probe).
- Subject and body went out in UTF-8 without any setting.
- **The content type of an attachment comes from its value.** `email:attachments` takes an object of names and values:

| Value | Content type of the attachment |
|---|---|
| a variable that a script wrote with `output text/csv separator=";"` | `text/csv`, with charset and separator |
| `write(rows, "application/csv")` | `application/csv` |
| a text in an expression, `{"r.csv": "id;n"}` | `application/java`: a mail program may not know it. Use `"id;n" as String {mimeType: "text/csv"}` |
| an object, `{"r.json": {a: 1}}` | `application/java` with a serialized Java object, which no receiver can read. Write it with `write` first |
| `payload.attachments` of a mail that was read | the content type of the original |

## Connection

- Connecting, reading and writing time out after 5 seconds each by default (schema: `connectionTimeout`, `readTimeout`, `writeTimeout`, `timeoutUnit`). Raise them for large attachments.
- **A kept IMAP connection that the server has closed makes the next call fail.** Measured with a restart of the server: the next `email:list-imap` failed once with `EMAIL:ACCESSING_FOLDER`, also with `<reconnect>` inside the operation, and the call after it worked. Mail servers also close quiet connections, so a scheduler with long pauses can meet this. Two ways out worked:
  - `<until-successful maxRetries="1" millisBetweenRetries="500">` around `email:list-imap` alone, not around the loop.
  - `<pooling-profile maxIdle="0"/>` as a child of `email:imap-connection`. No connection is kept, so each operation opens its own: a list and 10 moves took 11 connections instead of 2 (measured outside the probe). Use it for a few mails for each run only.

  `email:send` worked after the restart without any of this (measured outside the probe).
- `email:smtp-connection` and `email:imap-connection` use no TLS; `email:smtps-connection` and `email:imaps-connection` use TLS from the start. For a server that wants STARTTLS on port 587, set the connection properties `mail.smtp.starttls.enable` and `mail.smtp.starttls.required` to `true` (JavaMail documentation, not measured): without `required`, the login and the mail can go out unencrypted when the server does not offer it.

## Error types

| What happened | Error type |
|---|---|
| wrong login, IMAP | `EMAIL:INVALID_CREDENTIALS` |
| no server at the address, IMAP (measured: the host exists, the port is closed) | `EMAIL:UNKNOWN_HOST` |
| wrong login or no server, SMTP | `EMAIL:CONNECTIVITY` |
| no such folder | `EMAIL:ACCESSING_FOLDER` |
| `emailId` not in the folder | `EMAIL:EMAIL_NOT_FOUND` |
| no recipient, or an address that is not valid | `EMAIL:SEND` |
