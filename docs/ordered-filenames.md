# Numbering existing pages

`scripts/number_onenote_pages.py` numbers an already edited SilverBullet space
without exporting or replacing the notes from the OneNote archive.

- Number: `(onenote_order + 1) * 10`, zero-padded to at least four digits.
- Leaf: `0140-Example.md`; parent: `0130-Parent/index.md`.
- Notebook/section folders and documents without `onenote_order` keep their names.
- `title` and `onenote_order` are preserved. `onenote_filename_order` records the
  applied prefix, so rerunning does not add another prefix or strip original title numbers.
- Names use `-`, not `.`, because SilverBullet can interpret an ASCII-only word
  following a dot as a file extension.
- Existing local Markdown/wiki links and image references are updated. External
  links and fenced code are not rewritten. Previously broken links are listed
  privately in the journal, not guessed or silently repaired.
- Leaf attachment folders keep their names; attachment contents are never rewritten.

Stop editors and scheduled writers before applying. Put the journal **outside
the served space and outside public Git**: it contains original note bodies.

```sh
python3 scripts/number_onenote_pages.py \
  --space /path/to/space --journal /private/numbering-preview

# Use a NEW journal directory for the actual run.
python3 scripts/number_onenote_pages.py \
  --space /path/to/space --journal /private/numbering-applied --apply
```

For installations with RAG/OCR sidecars, use the RAG repository's
`scripts/numbered_path_migration.py` bridge instead of a standalone apply. It
moves path-bound OCR state and prepares guarded index relocation, preserving
paid image results. Re-index changed text and clear search-result caches before
resuming users. The export archive itself does not need to be renamed.

`manifest.json` contains old/new paths and Markdown SHA-256 values. `before/`
contains originals; `operations.json` records ordered operations. Attachments are
verified by unchanged inode, size and mtime. A quiesced standalone migration can
be rolled back with `--journal /private/numbering-applied --rollback`; later
edits are rejected rather than overwritten. An integrated RAG migration also
requires restoring its separate OCR and DB journal, so never roll back just the
files while indexers are active.
