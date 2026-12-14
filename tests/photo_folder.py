"""Make a folder of the fictional test family's photos with XMP, as digiKam, Lightroom or
Picasa would leave it, for Paper Folk's folder source.

Face names and boxes come from tests/assets/family/faces.json; dates, favourites
(5 stars) and albums (sub-folders) from manifest.json. The photos take turns at three
ways of storing the XMP, so all of them are tested:
  - a Lightroom-style sidecar "photo.xmp" with MWG regions written as elements;
  - a digiKam-style sidecar "photo.jpg.xmp" with MWG regions written as attributes,
    Microsoft regions and PersonInImage;
  - XMP embedded in the JPEG (MWG regions), no sidecar.
Every tenth photo has no date in its XMP; it keeps the date in a sidecar-less EXIF
DateTimeOriginal instead. The folder has no birthdays.

When the family's photos are not there (the Docker image leaves them out), plain
stand-in photos of the same kind are drawn instead, so the tests still run.

    python tools/testdata/make_photo_folder.py /tmp/family-folder
"""

import json
import os
import shutil

FAMILY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "family")
STAND_IN = (1440, 1075)

HEAD = ('<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
        ' <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n')
TAIL = ' </rdf:RDF>\n</x:xmpmeta>\n<?xpacket end="w"?>'
NS = ('xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:exif="http://ns.adobe.com/exif/1.0/" '
      'xmlns:mwg-rs="http://www.metadataworkinggroup.com/schemas/regions/" '
      'xmlns:stArea="http://ns.adobe.com/xmp/sType/Area#" '
      'xmlns:stDim="http://ns.adobe.com/xap/1.0/sType/Dimensions#"')


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")


def centre(box):
    x1, y1, x2, y2 = box
    return (x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1


def lightroom(faces, size, rating, taken):
    """MWG regions written as elements (rdf:parseType="Resource"), as Lightroom does."""
    items = []
    for f in faces:
        x, y, w, h = centre(f["box"])
        name = f"<mwg-rs:Name>{esc(f['name'])}</mwg-rs:Name>" if f["name"] else ""
        items.append(f'''       <rdf:li rdf:parseType="Resource">
        <mwg-rs:Area rdf:parseType="Resource"><stArea:x>{x:.5f}</stArea:x><stArea:y>{y:.5f}</stArea:y><stArea:w>{w:.5f}</stArea:w><stArea:h>{h:.5f}</stArea:h><stArea:unit>normalized</stArea:unit></mwg-rs:Area>
        <mwg-rs:Type>Face</mwg-rs:Type>{name}
       </rdf:li>''')
    date = f"<exif:DateTimeOriginal>{taken}</exif:DateTimeOriginal>" if taken else ""
    return HEAD + f'''  <rdf:Description rdf:about="" {NS}>
   <xmp:Rating>{rating}</xmp:Rating>{date}
   <mwg-rs:Regions rdf:parseType="Resource">
    <mwg-rs:AppliedToDimensions rdf:parseType="Resource"><stDim:w>{size[0]}</stDim:w><stDim:h>{size[1]}</stDim:h><stDim:unit>pixel</stDim:unit></mwg-rs:AppliedToDimensions>
    <mwg-rs:RegionList>
     <rdf:Bag>
{chr(10).join(items)}
     </rdf:Bag>
    </mwg-rs:RegionList>
   </mwg-rs:Regions>
  </rdf:Description>
''' + TAIL


def digikam(faces, size, rating, taken):
    """MWG regions as attributes, Microsoft regions and PersonInImage, as digiKam does."""
    mwg, mp = [], []
    for f in faces:
        x, y, w, h = centre(f["box"])
        name = f' mwg-rs:Name="{esc(f["name"])}"' if f["name"] else ""
        mwg.append(f'''      <rdf:li><rdf:Description mwg-rs:Type="Face"{name}>
       <mwg-rs:Area stArea:x="{x:.5f}" stArea:y="{y:.5f}" stArea:w="{w:.5f}" stArea:h="{h:.5f}" stArea:unit="normalized"/>
      </rdf:Description></rdf:li>''')
        x1, y1, x2, y2 = f["box"]
        if f["name"]:
            mp.append(f'''      <rdf:li MPReg:PersonDisplayName="{esc(f['name'])}" MPReg:Rectangle="{x1:.5f}, {y1:.5f}, {x2 - x1:.5f}, {y2 - y1:.5f}"/>''')
    people = "".join(f"<rdf:li>{esc(f['name'])}</rdf:li>" for f in faces if f["name"])
    date = f' exif:DateTimeOriginal="{taken}"' if taken else ""
    return HEAD + f'''  <rdf:Description rdf:about="" {NS}
    xmlns:MP="http://ns.microsoft.com/photo/1.2/" xmlns:MPRI="http://ns.microsoft.com/photo/1.2/t/RegionInfo#"
    xmlns:MPReg="http://ns.microsoft.com/photo/1.2/t/Region#" xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/"
    xmp:Rating="{rating}"{date}>
   <Iptc4xmpExt:PersonInImage><rdf:Bag>{people}</rdf:Bag></Iptc4xmpExt:PersonInImage>
   <mwg-rs:Regions><rdf:Description>
    <mwg-rs:AppliedToDimensions stDim:w="{size[0]}" stDim:h="{size[1]}" stDim:unit="pixel"/>
    <mwg-rs:RegionList><rdf:Bag>
{chr(10).join(mwg)}
    </rdf:Bag></mwg-rs:RegionList>
   </rdf:Description></mwg-rs:Regions>
   <MP:RegionInfo><rdf:Description><MPRI:Regions><rdf:Bag>
{chr(10).join(mp)}
   </rdf:Bag></MPRI:Regions></rdf:Description></MP:RegionInfo>
  </rdf:Description>
''' + TAIL


def _open(src, i):
    """The photo, or a plain stand-in when the family's photos are not there."""
    from PIL import Image
    if os.path.exists(src):
        return Image.open(src)
    return Image.new("RGB", STAND_IN, (60 + i * 37 % 160, 90 + i * 53 % 140, 120 + i * 71 % 120))


def make(dest, family=FAMILY):
    """Fill dest (created) with the family's photos and XMP. Returns {asset key: path}."""
    from PIL import Image
    manifest = json.load(open(os.path.join(family, "manifest.json"), encoding="utf-8"))
    faces = json.load(open(os.path.join(family, "faces.json"), encoding="utf-8"))
    os.makedirs(dest, exist_ok=True)
    out = {}
    for i, a in enumerate(manifest["assets"]):
        src = os.path.join(family, a["file"])
        folder = os.path.join(dest, a["album"]) if a["album"] else dest
        os.makedirs(folder, exist_ok=True)
        name = os.path.basename(a["file"])
        path = os.path.join(folder, name)
        with _open(src, i) as im:
            size = im.size
        rating = 5 if a["favourite"] else (i % 4)  # 0 to 3 stars: not favourites
        taken = None if i % 10 == 9 else a["taken"].rstrip("Z")
        fs = faces.get(a["key"], [])
        style = i % 3
        if style == 2 or taken is None:
            # Embedded XMP; with no XMP date the EXIF DateTimeOriginal is the date taken.
            with _open(src, i) as im:
                exif = im.getexif()
                if taken is None:
                    exif.get_ifd(0x8769)[0x9003] = a["taken"][:19].replace("-", ":").replace("T", " ")
                im.save(path, "JPEG", quality=92, exif=exif,
                        xmp=lightroom(fs, size, rating, taken).encode("utf-8"))
        else:
            if os.path.exists(src):
                shutil.copyfile(src, path)
            else:
                with _open(src, i) as im:
                    im.save(path, "JPEG", quality=85)
            if style == 0:
                side, text = os.path.splitext(path)[0] + ".xmp", lightroom(fs, size, rating, taken)
            else:
                side, text = path + ".xmp", digikam(fs, size, rating, taken)
            with open(side, "w", encoding="utf-8") as f:
                f.write(text)
        out[a["key"]] = path
    return out
