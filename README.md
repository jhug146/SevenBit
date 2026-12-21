# SevenBit
Upload, translation and download tool for eBay's REST API.

## SKU Wash Codes

SKUs (`SK-NNNNNN`) are obfuscated into 5-character hex wash codes for external use. Use these Excel formulas to convert between them.

### Encode — `SK-NNNNNN` to wash code

> Assumes the SKU is in cell **A1**

```excel
=DEC2HEX(MOD(234571*VALUE(MID(A1,4,100))+517834,1000000),5)
```

### Decode — wash code to `SK-NNNNNN`

> Assumes the wash code is in cell **B1**

```excel
="SK-"&TEXT(MOD(167331*(HEX2DEC(B1)-517834),1000000),"000000")
```

| Input | Output |
|-------|--------|
| `SK-000001` | `B7B15` |
| `B7B15` | `SK-000001` |

---

## Vinted form check

Before the first Vinted upload each day (or when you press **Check Vinted**), the app fills in a made-up
listing, reads every field back and leaves without uploading or saving a draft.

- **Green**: everything works.
- **Amber**: everything works, but Vinted has changed the form since the last good check.
- **Red**: a field is broken. Vinted uploads are blocked until a check passes.

If a field has been renamed, the check looks for it by its visible label, tries it out and offers **Apply fix**.
That updates `vinted_form.py` and runs the check again. Nothing is changed without that click.

Evidence for amber and red checks is saved in `vinted_checks/`. Field names live in
`upload/destinations/vinted_form.py`; that is usually the only file to edit when Vinted renames something.

---

## Setup

```bash
pip install -r requirements.txt
python __main__.py
```

