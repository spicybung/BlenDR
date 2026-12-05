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

import os
import struct
import zlib

from .resource import read_resource_stream
from .zdr import DRAWABLE_HEADER_SIZE, check_drawable_header, read_drawable, read_drawable_name
from .ztd import TEXTURE_HEADER_SIZE, check_texture_header, read_texture_dictionary


SCAN_SIZE = 1024 * 1024
PREFIX_SIZE = 64 * 1024
HEADER_SIZE = 64
MAGIC = b'9FPR'


#######################################################
def read_archive_header(stream, offset=0, end=None):
    if end is None:
        stream.seek(0, os.SEEK_END)
        end = stream.tell()
    if offset < 0 or end < offset or end - offset < HEADER_SIZE:
        raise ValueError('The RPF9 archive header is incomplete.')
    stream.seek(offset)
    data = stream.read(HEADER_SIZE)
    if len(data) != HEADER_SIZE or data[:4] != MAGIC:
        raise ValueError('This is not an RPF9 archive.')

    payload_start, toc_end, trailing_size = struct.unpack_from('<III', data, 4)
    archive_size = end - offset
    if payload_start < HEADER_SIZE or payload_start > archive_size:
        raise ValueError('The RPF9 directory extends beyond this file.')
    if toc_end < HEADER_SIZE or toc_end > payload_start:
        raise ValueError('The RPF9 directory has an invalid end position.')
    if trailing_size > archive_size - payload_start:
        raise ValueError('The RPF9 trailing data extends beyond this file.')
    columns, trailer_columns, entries = struct.unpack_from('<HHI', data, 0x20)
    index_width, flags, cipher = struct.unpack_from('<BBB', data, 0x2c)
    if trailer_columns > columns or index_width not in (1, 2, 4):
        raise ValueError('The RPF9 directory layout is invalid.')
    return {
        'offset': offset, 'end': end,
        'archive_id': struct.unpack_from('<Q', data, 0x10)[0],
        'directory_end': offset + toc_end,
        'payload_start': offset + payload_start,
        'payload_end': end - trailing_size,
        'trailing_size': trailing_size,
        'column_count': columns, 'trailer_column_count': trailer_columns,
        'entry_count': entries, 'index_width': index_width,
        'flags': flags, 'directory_cipher': cipher,
    }


#######################################################
def archive_scan_range(stream):
    stream.seek(0, os.SEEK_END)
    end = stream.tell()
    stream.seek(0)
    if stream.read(4) == MAGIC:
        header = read_archive_header(stream, end=end)
        return header['payload_start'], header['payload_end']
    return 0, end


#######################################################

def find_resource_offsets(stream, start=0, end=None):
    # // Find aligned zlib candidates; each candidate still needs resource validation
    if start < 0 or (end is not None and end < start):
        raise ValueError('The resource search range is invalid.')
    position = start
    previous = b''
    while True:
        stream.seek(position)
        if end is not None and position >= end:
            return
        chunk = stream.read(SCAN_SIZE if end is None else min(SCAN_SIZE, end - position))
        if not chunk:
            return
        data = previous + chunk
        base = position - len(previous)
        search_from = 0
        while True:
            match = data.find(b'\x78', search_from)
            if match == -1 or match + 1 >= len(data):
                break
            search_from = match + 1
            offset = base + match
            if offset < start or offset % 16:
                continue
            flags = data[match + 1]
            if flags & 0x20 or ((0x78 << 8) | flags) % 31:
                continue
            yield offset
        previous = chunk[-1:]
        position += len(chunk)


#######################################################
def read_drawable_prefix(stream, offset):
    stream.seek(offset)
    compressed = stream.read(PREFIX_SIZE)
    try:
        data = zlib.decompressobj().decompress(compressed, DRAWABLE_HEADER_SIZE)
    except zlib.error:
        return None
    if not check_drawable_header(data):
        return None
    return data


#######################################################
def read_rpf_drawables(filepath, name_filter='', max_models=1, lod=0, errors=None):
    if not isinstance(max_models, int) or not 1 <= max_models <= 100:
        raise ValueError("Choose a model limit between 1 and 100.")
    if lod not in range(4):
        raise ValueError("Choose detail level 0, 1, 2 or 3.")

    filepath = os.fspath(filepath)
    name_filter = name_filter.casefold()
    found = 0
    last_end = 0
    failures = []
    with open(filepath, 'rb') as stream:
        start, end = archive_scan_range(stream)
        for offset in find_resource_offsets(stream, start, end):
            if offset < last_end or read_drawable_prefix(stream, offset) is None:
                continue
            try:
                resource = read_resource_stream(stream, offset)
                resource['source_path'] = filepath
                name = read_drawable_name(resource['system_data'])
                last_end = resource['source_end']
                if name_filter and name_filter not in name.casefold():
                    continue
                drawable = read_drawable(resource, lod=lod)
            except ValueError as error:
                failure = {'offset': offset, 'message': str(error)}
                failures.append(failure)
                if errors is not None:
                    errors.append(failure)
                continue

            yield drawable
            found += 1
            if found >= max_models:
                return

    if found == 0:
        message = "No readable VI drawables matched this file and model name."
        if failures:
            first = failures[0]
            message += f" First rejected resource at 0x{first['offset']:X}: {first['message']}"
        raise ValueError(message)


#######################################################

def read_texture_prefix(stream, offset):
    stream.seek(offset)
    compressed = stream.read(PREFIX_SIZE)
    try:
        data = zlib.decompressobj().decompress(compressed, TEXTURE_HEADER_SIZE)
    except zlib.error:
        return None
    if not check_texture_header(data):
        return None
    return data


#######################################################
def read_rpf_textures(filepath, name_filter='', max_dictionaries=None, errors=None):
    if max_dictionaries is not None:
        if not isinstance(max_dictionaries, int) or not 1 <= max_dictionaries <= 10000:
            raise ValueError("Choose a dictionary limit between 1 and 10000.")

    filepath = os.fspath(filepath)
    name_filter = name_filter.casefold()
    found = 0
    last_end = 0
    failures = []
    with open(filepath, 'rb') as stream:
        start, end = archive_scan_range(stream)
        for offset in find_resource_offsets(stream, start, end):
            if offset < last_end or read_texture_prefix(stream, offset) is None:
                continue
            try:
                resource = read_resource_stream(stream, offset)
                resource['source_path'] = filepath
                last_end = resource['source_end']
                dictionary = read_texture_dictionary(resource)
            except ValueError as error:
                failure = {'offset': offset, 'message': str(error)}
                failures.append(failure)
                if errors is not None:
                    errors.append(failure)
                continue

            if name_filter:
                dictionary['textures'] = [
                    texture for texture in dictionary['textures']
                    if name_filter in texture['name'].casefold()
                ]
                if not dictionary['textures']:
                    continue
            yield dictionary
            found += 1
            if max_dictionaries is not None and found >= max_dictionaries:
                return

    if found == 0:
        message = "No readable VI texture dictionaries matched this file and texture name."
        if failures:
            first = failures[0]
            message += f" First rejected resource at 0x{first['offset']:X}: {first['message']}"
        raise ValueError(message)
