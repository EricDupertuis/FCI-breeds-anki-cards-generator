# FCI Breeds Anki Deck Generator

## How to

- Python 3.13 or close it's not that complex of a project
- python -m pip install requests genanki

## Usage

Download images and build the Anki deck

    python .\make_fci_anki.py

Only download images

    python .\make_fci_anki.py --download-images

Only build the Anki deck (use existing and manually added images)

    python .\make_fci_anki.py --build-deck

Force redownload of images

    py .\make_fci_anki.py --redownload

## Where everything ends up

In the `out` folder you'll find:

- A `media` folder where the images are downloaded
- the `fci_breeds_flashcards.apkg` that you can import in anki
- in `out\reports\breeds_missing_image_url.csv` is the list of breeds that have no image URL
- in `out\reports\image_manifest.csv`, the list of expected filenames for each breed

To add an image manually:

- Open `image_manifest.csv`
- Copy the expected_filename
- Put your image file in: `out\media\<expected_filename>`

Then you can re-run `python .\make_fci_anki.py --build-deck`

It will create cards for any breed whose expected image file exists.

Have fun learning there's like 300+ breeds !