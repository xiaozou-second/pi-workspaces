"""Append classes.dex to a freshly linked APK zip."""
import sys
import zipfile

apk, dex = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(apk, "a", zipfile.ZIP_DEFLATED) as zf:
    zf.write(dex, "classes.dex")
