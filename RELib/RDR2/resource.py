# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #
#      *     *       *                 *       *       *         *    #
#  *      //   ) )      *        *       //    ) ) //   ) )           #
#        //___/ /  //  ___   *    __ *  //    / / //___/ /     *      #
#   *   / __  (   // //___) ) //   ) ) //    / / / ___ (              #
#      //    ) ) // //       //   / / //    / / //   | |   *      *   #
#     //____/ / // ((____   //   / / //____/ / //    | |              #
# BlenDR - Blender scripts to work with R* RAGE/openFormat file types #
# 2024 - 2027 SpicyBung                                               #
# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.

# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

import io
import os
import struct
import zlib

from .oodle import read_stored_blocks


SYSTEM_BASE = 0x50000000
GRAPHICS_BASE = 0x60000000
MAX_RESOURCE_SIZE = 1024 * 1024 * 1024
READ_CHUNK_SIZE = 1024 * 1024
MAX_STORED_SIZE = MAX_RESOURCE_SIZE + 16 * 1024 * 1024


#######################################################
# Read the size and version from the two resource page words.
#######################################################
def read_resource_header(data):
    if len(data) < 16:
        raise ValueError('The RSC8 resource header is incomplete.')
    magic, info, virtual_word, physical_word = struct.unpack_from('<4sIII', data)
    if magic != b'RSC8':
        raise ValueError('This is not an RSC8 resource.')
    virtual_size = virtual_word & 0xFFFFFFF0
    physical_size = physical_word & 0xFFFFFFF0
    if virtual_size + physical_size > MAX_RESOURCE_SIZE:
        raise ValueError('The RSC8 resource is too large to read.')
    code = (info >> 8) & 31
    return {
        'info': info,
        'resource_id': info & 0xFF,
        'version': ((virtual_word & 15) << 4) | (physical_word & 15),
        'virtual_word': virtual_word,
        'physical_word': physical_word,
        'system_size': virtual_size,
        'graphics_size': physical_size,
        'compression': 'none' if code == 31 else 'deflate' if code == 0 else 'oodle' if code == 1 else 'unknown',
        'compression_code': code,
        'signature_type': (info >> 13) & 7,
        'encryption_key_id': (((info >> 16) & 0xFF) - 1) & 0xFF,
        'encryption_config': (info >> 24) & 0xFF,
    }


#######################################################
# Check the whole raw deflate stream and its decoded size.
#######################################################
def read_deflate_stream(stream, expected_size):
    decoder = zlib.decompressobj(-15)
    output = bytearray()
    try:
        while True:
            chunk = stream.read(READ_CHUNK_SIZE)
            if not chunk:
                break
            if decoder.eof:
                if any(chunk):
                    raise ValueError('The RSC8 deflate stream has unexpected trailing data.')
                continue
            output.extend(decoder.decompress(chunk, expected_size - len(output) + 1))
            if len(output) > expected_size or decoder.unconsumed_tail:
                raise ValueError('The RSC8 deflate output is larger than its declared pages.')
            if decoder.eof and any(decoder.unused_data):
                raise ValueError('The RSC8 deflate stream has unexpected trailing data.')
        output.extend(decoder.flush())
    except zlib.error as error:
        raise ValueError('The RSC8 deflate stream could not be decoded.') from error
    if not decoder.eof or len(output) != expected_size:
        raise ValueError('The RSC8 deflate stream does not match its declared pages.')
    return output


#######################################################
def read_deflate(data, expected_size):
    return bytes(read_deflate_stream(io.BytesIO(data), expected_size))


#######################################################
# Keep the system and graphics pages separate.
#######################################################
def read_resource_stream(stream, source_path='', allow_decrypted=False, independent_kraken=False,
                         cipher_material=None):
    data = bytearray()
    while len(data) < 16:
        chunk = stream.read(16 - len(data))
        if not chunk:
            break
        data.extend(chunk)
    header = read_resource_header(data)
    if header['signature_type'] and not allow_decrypted:
        raise ValueError('Signed RSC8 resources must be extracted before importing.')
    if header['encryption_key_id'] != 0xFF and not allow_decrypted:
        if cipher_material is None:
            raise ValueError('This RSC8 resource is encrypted. Supply its RDR2 key before importing.')
        if cipher_material.get('key_id') != header['encryption_key_id']:
            raise ValueError('The supplied RDR2 key ID does not match this resource.')
        from .encryption import decrypt_resource_body
        encrypted = bytearray()
        while True:
            chunk = stream.read(READ_CHUNK_SIZE)
            if not chunk:
                break
            if len(chunk) > MAX_STORED_SIZE - len(encrypted):
                raise ValueError('The encrypted RSC8 resource is too large to read.')
            encrypted.extend(chunk)
        try:
            body = decrypt_resource_body(encrypted, header['encryption_config'],
                                         cipher_material['context'], cipher_material['key'],
                                         cipher_material['iv'],
                                         0x80000 if header['compression'] != 'none' else
                                         max(1, header['system_size'] + header['graphics_size']))
        except KeyError as error:
            raise ValueError('The RDR2 cipher information is incomplete.') from error
        stream = io.BytesIO(body)
    expected_size = header['system_size'] + header['graphics_size']
    if header['compression'] == 'none':
        pages = bytearray()
        while len(pages) < expected_size:
            chunk = stream.read(min(READ_CHUNK_SIZE, expected_size - len(pages)))
            if not chunk:
                raise ValueError('The RSC8 resource pages are incomplete.')
            pages.extend(chunk)
        while True:
            chunk = stream.read(READ_CHUNK_SIZE)
            if not chunk:
                break
            if any(chunk):
                raise ValueError('The RSC8 resource has unexpected trailing data.')
    elif header['compression'] == 'deflate':
        pages = read_deflate_stream(stream, expected_size)
    elif header['compression'] == 'oodle':
        try:
            pages = read_stored_blocks(stream, expected_size, independent_kraken)
        except ValueError as error:
            raise ValueError('Oodle-compressed RSC8 resource could not be read: {}'.format(error)) from error
    else:
        raise ValueError('This RSC8 compression type is not supported.')
    view = memoryview(pages)
    header['system_data'] = bytes(view[:header['system_size']])
    header['graphics_data'] = bytes(view[header['system_size']:])
    header['source_path'] = os.fspath(source_path)
    return header


#######################################################
def read_resource_bytes(data, source_path='', allow_decrypted=False, independent_kraken=False,
                        cipher_material=None):
    return read_resource_stream(io.BytesIO(data), source_path, allow_decrypted, independent_kraken,
                                cipher_material)


#######################################################
def read_resource(filepath, allow_decrypted=False, independent_kraken=False, cipher_material=None):
    with open(filepath, 'rb') as source:
        return read_resource_stream(source, filepath, allow_decrypted, independent_kraken,
                                    cipher_material)


#######################################################
# Resolve pointers only within the pages they name.
#######################################################
def read_pointer(resource, pointer, length=0):
    if length < 0 or pointer < 0:
        raise ValueError('Invalid RSC8 pointer or length.')
    if pointer >= GRAPHICS_BASE:
        data = resource['graphics_data']
        offset = pointer - GRAPHICS_BASE
    elif pointer >= SYSTEM_BASE:
        data = resource['system_data']
        offset = pointer - SYSTEM_BASE
    else:
        raise ValueError('The RSC8 pointer does not point to a resource page.')
    if offset > len(data) or length > len(data) - offset:
        raise ValueError('The RSC8 pointer exceeds its resource page.')
    return data[offset:offset + length]
