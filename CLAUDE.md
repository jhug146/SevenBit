# SevenBit uploader

SevenBit is a Python desktop app that lists second-hand jeans on eBay, the Loved Jeans website and Vinted from one spreadsheet.

This file is for agents working on SevenBit itself, and for agents working on the two systems connected to it:

- **Web server**: the Loved Jeans website, `https://www.lovedjeans.co.uk`. SevenBit sends it items and photos, and reads Vinted sales and the deleter's status from it.
- **Deleter**: a separate program. SevenBit never talks to it directly. It only asks the web server whether the deleter is running.

Neither system's code is in this repo. Everything below describes SevenBit's side, taken from its code. Check the server's or deleter's own code for how they behave internally.

## What matters most to the other systems

1. **The SKU is the only shared key.** The website is the record of where every item has been uploaded, so every destination's result must be sent to it. SevenBit keeps no lasting record of its own. It sends eBay's item number and Vinted's URL to the website (`ebay_item_id`, `vinted_url`), but either can be blank, and items uploaded before January 2027 have neither. Otherwise match by SKU, or by wash code on Vinted.
2. **Vinted shows a wash code, not the SKU.** It is the `#XXXXX` at the end of the title. See "SKUs and wash codes".
3. **One item can be live in several places.** Each listing has a quantity of 1, so a sale in one place means the others need to come down.
4. **Uploads can partly succeed.** Nothing is rolled back. An item may be on eBay but not the website, or the reverse.
5. **Uploading a SKU again is not blocked.** SevenBit doesn't check whether it is already listed. Each eBay upload uses a new idempotency key, so a repeat can create a second listing. The website receives the same POST again, and should reply `Success` to a duplicate. The repeat may have blank `ebay_item_id`, `vinted_status` or `vinted_url`, which shouldn't overwrite saved values.
6. **SevenBit only creates.** It has no code to edit, end or delete a listing anywhere.

## How an upload works

1. **Import**: the user picks a CSV. The first row is headers and each later row is one item (`ui/tkinter/utils.py`, `upload/models/item_list.py`).
2. **Validate**: the title must be 80 characters or fewer and the price between £7 and £100 (`user/upload.json`). If any item fails, the upload doesn't start.
3. **Choose items**: all, specific SKUs, or a range, with an optional delay between items.
4. **Enrich**: extra fields are worked out from the spreadsheet columns (`upload/translation/specifics_builder.py`).
5. **Translate**: a version is made for each enabled eBay site, with currency conversion (`upload/translation/`).
6. **For each item, in order** (`upload/upload.py`):
   1. Photos are uploaded to each enabled destination, one destination at a time.
   2. The item is sent to eBay and Vinted in parallel.
   3. When they have finished, it is sent to the website along with how they went. It is sent even if they failed.
      Until the website replies `Success`, the upload is kept in `unreported_uploads/` (`upload/destinations/unreported.py`). The next time that account uploads anything, leftovers are sent in the background, so **an item can reach the server days late**. Photos that failed are sent again too.
   4. The next item starts after any Vinted pause.

If eBay photos fail, the whole item is skipped everywhere. If website photos fail, the error is shown but **the item is still sent to the website**, so the server can receive an item with no photos. The exception is "fast images" mode, where a website photo failure skips the item.

### Destinations

| Toggle | Destination | On by default | Code |
|---|---|---|---|
| `UK` | eBay UK | Yes | `upload/destinations/ebay.py` |
| `SQL` | Loved Jeans website | Always on, can't be switched off | `upload/destinations/loved_jeans.py` |
| `Vinted` | Vinted | No | `upload/destinations/vinted.py` |
| `US` `AUS` `FR` `DE` `IT` `ES` | Other eBay sites | No, and hidden in the UI | `upload/destinations/ebay.py` |
| `IMG` | "Fast images": eBay uses photo URLs hosted by the website | No | `EbayImageStore` in `ebay.py` |

An account can limit its destinations with `allowed_destinations`. This is the only way the website is left out: an account whose list doesn't include `SQL` never sends to it.

## Web server API used by SevenBit

All calls are form-encoded `POST`s with `username` and `password` in the body. There are no tokens or sessions to set up. The credentials, base URL and the two upload paths are in `user/accounts.json`, which is private and not in git. `/upload_image/` has its own username and password. The other three endpoints use the item upload ones.

Changing a path, field name or reply text below will break SevenBit unless both sides change together.

### `POST /upload_image/`

Called before `/upload_item/`, once per item.

| Field | Value |
|---|---|
| `username`, `password` | Image upload login |
| `sku` | e.g. `SK-123456` |
| `title` | Listing title |
| `urls` | The text `file` when photos are attached, otherwise a JSON list of photo URLs |
| `file0`, `file1`, … | Photo files (multipart), in spreadsheet order. The filename sent is just `file0` etc., with no extension |

The reply must be a 2xx status with a body that starts with exactly this text, followed by a JSON list:

```
Success - Images uploaded: ["https://...", "https://..."]
```

Anything else counts as a failure. In fast images mode this list becomes the eBay listing's photos, so the URLs must be public and in the same order.

### `POST /upload_item/`

| Field | Value |
|---|---|
| `username`, `password` | Item upload login |
| `item` | JSON object, described below |

Success is judged **only** by whether the reply contains the word `Success` (capital S). The status code is ignored, so an error reply must never contain that word. On failure the reply text is shown to the user, so make it readable.

Keys in `item` (from `field_mapping` in `user/upload.json`; values are normally strings):

| Key | Source | Notes |
|---|---|---|
| `title`, `sku` | Spreadsheet | |
| `price` | Spreadsheet | GBP, same as eBay UK |
| `description` | `eBay Condition Description` | Not the HTML description. Empty if the column is missing |
| `ebayCondition` | Worked out from `Condition 1` | See "Condition codes" |
| `condition1`, `condition2`, `condition3` | Spreadsheet | `Condition 4` goes to eBay and Vinted but is **not sent to the website** (known gap) |
| `tagWidth`, `tagLength` | `Tag W`, `Tag L` | Size on the label, in inches |
| `waist`, `insideLeg`, `outsideLeg`, `rise`, `hem` | Spreadsheet | Measured, in inches |
| `brand`, `model`, `colour`, `closure`, `fit`, `fabricWash`, `exactMaterial`, `womenUKSize` | Matching `IS_` columns | `fabricWash` is the maker's wash, not the SKU wash code |
| `gender` | `IS_Department` | `Men` or `Women` |
| `size` | `{Waist}` | Measured waist |
| `insideLegMeasured`, `inseam` | `{Inside Leg} in` | e.g. `32 in` |
| `waistCirc` | `{Waist} in` | |
| `riseInches` | `{Rise} in` | |
| `riseIS` | Range based on `Rise` and gender | e.g. `Mid (10-12 in)` |
| `tagSize` | `W{Tag W} L{Tag L}` | |
| `measuredSize` | `W{Waist} L{Inside Leg}` | |
| `legStyle` | Copy of `IS_Style` | |
| `feature` | `Stretch`, or empty if `100% Cotton` | |
| `notes` | `Listed as Measured Size` if tag and measured sizes differ, otherwise empty | |
| `sizeType`, `garmentCare`, `occasion` | Fixed: `Regular`, `Machine Washable`, `Casual` | |
| `ebay_item_id` | eBay's reply | The item number alone, as a string, e.g. `123456789012`. Blank if eBay was off or failed, or its reply had no number. eBay UK's if several sites are on |
| `vinted_status` | Vinted result | `uploaded`, `draft`, `failed`, or blank if Vinted was off |
| `vinted_url` | Looked up on the Vinted profile | e.g. `https://www.vinted.co.uk/items/123`. Only ever set when the status is `uploaded`, and can still be blank then if the listing wasn't found |
| `paths` | Only semicolons, e.g. `;;;` | A photo count, not real paths: one fewer than the number of semicolons in the spreadsheet's `Path` cell |

### `POST /is_deleter_running/`

Sends `username` and `password`. The reply must be exactly `True` for the window title to say "Deleter Is Running". Any other reply, an error, or more than 10 seconds shows "Deleter Not Running", so that message can also mean the website is down. It is checked at start-up, when the account or item type changes, and when **Get Status** is pressed. It is information only and never blocks an upload.

### `POST /get_csv_vinted/`

Used by the **Vinted Sales** button. SevenBit saves the reply to a file as it is.

- Sends `username`, `password`, and optionally `from` and `to` as `YYYY-MM-DD`. Both days are included. Neither is sent for "All time".
- The reply is a UTF-8 CSV (a BOM is fine) within 60 seconds. The header row must include `order_number`. With no sales, return just the header row.
- Return 403 for a wrong login.
- Example from SevenBit's tests:

```
date,sku,code,title,price,buyer,order_postage,order_number
2026-12-24 13:16:00,SK-000001,#B7B15,"Jeans, blue",20.00,someone,2.99,1
```

## SKUs and wash codes

SKUs look like `SK-123456`. On Vinted the SKU is hidden behind a 5-character hex **wash code** (also called the Vinted code). The code is in `upload/destinations/sku_codec.py`:

```python
def encode_sku(sku):   # SK-000001 -> B7B15
    n = int(sku.split("-", 1)[-1])
    return format((234_571 * n + 517_834) % 1_000_000, "05X")

def decode_sku(code):  # B7B15 -> SK-000001
    n = (pow(234_571, -1, 1_000_000) * (int(code, 16) - 517_834)) % 1_000_000
    return f"SK-{n:06d}"
```

- **Always treat codes as text.** Excel and some parsers turn `0E994` into 0.
- Read the code from the end of a Vinted title with `#([0-9A-F]{5})$`.
- Valid codes stop at `F423F` (999,999). Anything higher isn't a real code.
- **The prefix is lost.** `SL-000001` and `SK-000001` give the same code, and decoding always returns `SK-`. Check for an `SL-` item before deleting anything based on a decoded code.
- Excel formulas for both directions are in `README.md`.

## How to find an item in each place

| Place | Find it by | Notes |
|---|---|---|
| eBay | The listing's SKU field | Fixed price, Good 'Til Cancelled, quantity 1. `inventoryTrackingBySku` is off, so eBay identifies listings by listing ID. Look up every active listing with that SKU |
| Website | `sku` | As sent to `/upload_item/` |
| Vinted | `#CODE` at the end of the title | May be a draft rather than live. See below |

## Spreadsheet columns

`Title`, `SKU`, `Price`, `Path`, `eBay Description`, `eBay Condition`, `eBay Condition Description`, `Condition 1` to `Condition 4`, `Waist`, `Inside Leg`, `Out. Leg`, `Rise`, `Hem`, `Tag W`, `Tag L`, and item specifics starting with `IS_` (`IS_Brand`, `IS_Model`, `IS_Style`, `IS_Fit`, `IS_Colour`, `IS_Department`, `IS_Closure`, `IS_Exact Material`, `IS_Fabric Wash`, …).

`Path` is a list of photo paths or URLs separated by semicolons. Photos are named like `P6046968.JPG`, and the highest-numbered one is the main (full front) shot. eBay and the website receive photos in `Path` order. Vinted receives them reversed.

### Condition codes

The code is set by the first match in `Condition 1`, ignoring case. If nothing matches, the spreadsheet's own `eBay Condition` is used.

| `Condition 1` contains | Code | Vinted condition |
|---|---|---|
| `in worn` | 3010 | Satisfactory |
| `new` | 1000 | New with tags |
| `in good` | 3000 | Good |
| `very` | 2990 | Very good |

## eBay

- Listings are created with the GraphQL `createListing` mutation. Photos go through eBay's Media API.
- Login uses an OAuth refresh token for each account (`ebay_oauth.py`), with the scopes `sell.inventory` and `sell.listing`. A deleter needs its own suitable eBay access.
- Setting the environment variable `EBAY_VALIDATE_ONLY=1` checks eBay listings without creating them. It does not affect the website or Vinted.

## Vinted (in the app)

There is no API for this, so SevenBit fills in the "Sell an item" form in Chrome using a saved login (`profiles/vinted`).

- **Title**: `[NEW] model style fit [Stretch] Jeans W32 x L32 colour #CODE`, using measured sizes and with repeated words removed.
- **Price**: `int((price - 2.40) / 1.06 + 3.00)`, in whole pounds.
- **Always**: material Denim, parcel Medium.
- **Read-back**: every field is checked before Upload is pressed. If anything is wrong, the item is **saved as a draft** and shown as a warning, so not every item sent to Vinted is live.
- **Speed**: it waits 45–150 seconds after each item, and 5–10 minutes after every 3–6 items. This holds up the whole queue, but the website is sent the item before the pause.
- **Finding the URL**: about a minute after uploading, it reads the shop's 20 newest listings and matches the wash code, trying twice at most. If Vinted refuses (403 or 429), Vinted uploads stop until SevenBit is restarted.
- **Daily form check**: before the first Vinted upload each day it fills in a made-up listing and leaves without saving. Red blocks Vinted uploads until a check passes. Results and `progress.log` are in `vinted_checks/`.
- **Field names** are all in `upload/destinations/vinted_form.py`, usually the only file to change when Vinted renames something.

## Code map

| Path | Purpose |
|---|---|
| `__main__.py`, `app.py` | Start-up, and where everything is connected |
| `upload/upload.py` | The upload loop |
| `upload/destinations/` | One class per destination, all based on `Destination` in `base.py` |
| `upload/models/` | `Item`, `ItemBatch` (one translated item per eBay site), results |
| `upload/translation/` | Worked-out fields, translation, eBay HTML and currency |
| `state/` | Loads the config, tracks the chosen account, item type and destinations |
| `ui/tkinter/` | The desktop interface, which is the one in use |
| `ui/website/` | A local Django interface, off by default (`USE_WEB_UI`). **This is not the Loved Jeans web server** |
| `user/upload.json`, `user/translation.json` | Settings for each item type |
| `user/accounts.json` | Logins and keys. Private: never commit, print or copy it |
| `updates.py` | Checks GitHub for a newer version |

`jeans` is the only item type that works. `polo shirt` is missing required settings and won't load.

Run the app with `python __main__.py` and the tests with `python run_tests.py`.

---

# Vinted shop notes (20–21 December 2026)

These come from a separate chat, where Claude listed jeans in the browser with the "vinted-jeans-listing" skill. **That is a different process from the app above.**

## The business

- Sells men's jeans (and some ladies') on eBay, about 3,200 pairs, and is gradually moving them onto Vinted.
- Vinted shop: **sarahughff** (a registered Vinted Pro business), `https://www.vinted.co.uk/member/69028568`.
- Stock data comes from an eBay/Sixbit spreadsheet with one row per pair.
- As of 20 December, all live Vinted listings had a code in the title.

## How the skill lists items

1. Check the profile so nothing is listed twice.
2. A Python script turns each spreadsheet row into the listing details. **Price is eBay price − 1.99, which is not the app's formula.**
3. A JavaScript form filler fills one tab per pair, and a tab is only ready when it says `ALL OK`.
4. The user adds the photos, checks the parcel is Medium and presses Upload.
5. Claude checks the profile for the new listings and keeps a code-and-URL spreadsheet.

Preferences:

- Batches of 10, with never more than 10 tabs open. Fill the whole batch, then the user uploads. No refilling during uploads.
- Include each pair's photo line in the hand-over, main photo first: `"P6046968.JPG" "P6046962.JPG" ...`
- Ask about every query in the sheet before the first batch: measurements that don't add up, typos, odd conditions.
- "Brand New With Tags" becomes "New with tags". Keep BNWT and suffixes like XP in capitals. Material is Denim only.
- Automating Vinted is against their terms, and the user knows this. Stop if Vinted shows any warning.

## Reading the Vinted profile

Useful for checking what is live or sold.

- From a logged-in tab: `/api/v2/wardrobe/69028568/items?page=N&per_page=96&order=newest_first`. It was about 10 pages, requested a few seconds apart.
- Each item has `id`, `title`, `is_closed` (sold), `is_reserved`, `is_hidden`, `is_draft`, `price` and `photos`.
- Date listed is the main photo's `high_resolution.timestamp` (Unix time). It changes if the main photo is replaced.
- On the page itself, each item's `title` attribute has the full title, brand, condition, size and price. The ID is in `data-testid="product-item-id-<ID>"`.
- Vinted's own item count can lag behind for a while.

## Sell form tips

- Plain IDs also work: `title`, `description`, `price`, `category`, `brand`, `size`, `condition`, `color`, `material`, and `package_type_selector_2` for Medium.
- Pick menu options by visible name, never by position. Avoid styling classes such as `web_ui__…`, which change often.
- Typing can drop letters. Set the value and fire `input` and `change` events instead.

## History and open items

- 20 December: 40 pairs listed from `claude_vinted_test.xlsx`. The profile then had 795 for sale and 98 sold, matching the user's records.
- 21 December: the user had 825 in their records and Vinted showed 826. The extra or duplicate listing still had to be found.
- Optional idea: compare the Vinted profile with eBay sales, to catch pairs sold on eBay that are still live on Vinted.
