#!/usr/bin/env python3
"""Decode this camera's V360 share QR using the user's installed APK.

Optional analysis dependencies: androguard, cryptography, Pillow, zxing-cpp.
No vendor key or device credential is embedded in this script.
"""

import argparse
import base64
import json
import os
from pathlib import Path
import zipfile

from androguard.core.dex import DEX
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives import padding
from loguru import logger
from PIL import Image
import zxingcpp


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('apk', type=Path)
    parser.add_argument('screenshot', type=Path)
    parser.add_argument('--output', type=Path, default=Path('diagnostics/share-decoded.json'))
    args = parser.parse_args()
    logger.remove()
    os.umask(0o077)
    result = zxingcpp.read_barcode(Image.open(args.screenshot))
    if not result:
        parser.error('No QR code found in the image')
    encrypted = base64.b64decode(result.text)
    with zipfile.ZipFile(args.apk) as archive:
        names = [name for name in archive.namelist() if name.endswith('.dex')]
        names.sort(key=lambda name: (name not in ('classes8.dex', 'classes10.dex'), name))
        for name in names:
            dex = DEX(archive.read(name))
            for cls in dex.get_classes():
                if cls.get_name() != 'Lcom/qianniao/base/utils/AesUtil;':
                    continue
                for field in cls.get_fields():
                    if field.get_name() != 'DATA_KEY':
                        continue
                    val = field.get_init_value()
                    if not val or not isinstance(val.get_value(), str):
                        continue
                    key = val.get_value().encode()
                    decryptor = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
                    data = decryptor.update(encrypted) + decryptor.finalize()
                    unpad = padding.PKCS7(128).unpadder()
                    value = json.loads((unpad.update(data) + unpad.finalize()).decode())
                    if not isinstance(value, dict) or not isinstance(value.get('pwd'), str):
                        parser.error('The decoded QR does not contain device credentials')
                    args.output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    with args.output.open('x') as destination:
                        json.dump(value, destination, indent=2)
                        destination.write('\n')
                    print('Device parameters saved privately:', args.output)
                    return
    parser.error('Unsupported APK: share QR cipher configuration was not found')


if __name__ == '__main__':
    main()
