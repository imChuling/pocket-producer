# Why the Nexus SDK is patched

This note explains the one-line local patch to the Audiotool Nexus SDK in
`frontend/patches/@audiotool__nexus.patch`, which pnpm applies on install.

## The symptom

With `@audiotool/nexus` 0.0.17, `transaction.insertSample()` throws
`TypeError: Cannot read properties of undefined (reading 'slice')` in
production builds made with a minifier (for example `next build`). The same
call works in the dev server and in Node. Any entity creation whose
overwrites contain nested messages is likely affected in the same way.

## Root cause

In `dist/synced-document-*.js`, the code that applies overwrites decides
whether a field value is an entity pointer by comparing protobuf message
classes **by constructor name**:

```js
// Un() in dist/synced-document-ywEybIAl.js:4302
if (t.T.name === q.name) {
  return new q({
    fieldIndex: a.fieldIndex.slice(),   // <- crashes
    entityId: a.entityId
  });
}
```

A minifier emits every message class as `class e { ... }`, so
`SomeMessage.name === "e"` for all of the SDK's generated message classes
(312 of them). The check then matches every message-typed field. A plain
nested message, such as the `region` parameters of `insertSample`, is
treated as a pointer, and its `fieldIndex` is undefined. Unminified builds
keep distinct class names, so only real `Pointer` fields match there.

## The patch

Compare the protobuf `typeName`, a string literal that minification leaves
intact:

```js
if (t.T.typeName === q.typeName) {
```

`q.typeName` is `"audiotool.document.v1.Pointer"`, set by the generated
`e(d, "typeName", "audiotool.document.v1.Pointer")` in
`dist/get-schema-location-details-*.js`. With the patch, insert and undo
work in production builds.

## A second issue (not fixed)

When a `modify()` transaction callback throws, the next `modify()` call
never runs its callback; the SDK's internal transaction lock appears not to
be released on exception. The patch makes this path harder to reach, but
any exception inside a transaction still hangs document edits for the rest
of the session.
