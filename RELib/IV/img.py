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

from .resource import (
    RESOURCE_LIMIT,
    get_graphics_size,
    get_system_size,
    has_zlib_header,
    read_resource_bytes,
)


SECTOR_SIZE = 2048
SCAN_SIZE = 1024 * 1024
READ_SIZE = 64 * 1024
RESOURCE_MAGIC = b'RSC\x05'


#######################################################

def find_resource_offsets(stream):
    position = 0
    previous = b''
    while True:
        stream.seek(position)
        chunk = stream.read(SCAN_SIZE)
        if not chunk:
            return
        data = previous + chunk
        base = position - len(previous)
        search_from = 0
        while True:
            match = data.find(RESOURCE_MAGIC, search_from)
            if match < 0:
                break
            search_from = match + len(RESOURCE_MAGIC)
            offset = base + match
            if offset >= 0 and offset % SECTOR_SIZE == 0:
                yield offset
        previous = chunk[-3:]
        position += len(chunk)


#######################################################
def get_resource_kind(version):
    if version == 110:
        return 'drawable'
    if version == 112:
        return 'fragment'
    if version == 8:
        return 'texture_dictionary'
    return 'resource'


#######################################################
def read_resource_span(stream, offset, max_size=RESOURCE_LIMIT):
    if not isinstance(max_size, int) or max_size < 256:
        raise ValueError("The IMG resource limit must be at least 256 bytes.")
    if not isinstance(offset, int) or offset < 0:
        raise ValueError("The IMG resource offset cannot be negative.")
    stream.seek(offset)
    header = stream.read(12)
    if len(header) != 12 or header[:4] != RESOURCE_MAGIC:
        raise ValueError("The IMG entry does not have a complete IV resource header.")

    version, flags = struct.unpack_from('<II', header, 4)
    system_size = get_system_size(flags)
    graphics_size = get_graphics_size(flags)
    total_size = system_size + graphics_size
    if system_size == 0 or total_size > max_size:
        raise ValueError("The IMG resource memory sizes are empty or exceed the limit.")

    start = stream.tell()
    first = stream.read(2)
    if not has_zlib_header(first):
        raise ValueError("This IMG recovery reader needs a complete zlib resource.")
    stream.seek(start)
    decoder = zlib.decompressobj()
    input_limit = total_size + total_size // 100 + READ_SIZE
    input_size = 0
    output_size = 0

    # Check the whole stream without keeping every model in memory.
    while not decoder.eof:
        chunk = stream.read(min(READ_SIZE, input_limit - input_size))
        if not chunk:
            raise ValueError("The IMG resource is cut short or exceeds its input limit.")
        input_size += len(chunk)
        pending = chunk
        while pending and not decoder.eof:
            limit = min(READ_SIZE, total_size - output_size + 1)
            try:
                unpacked = decoder.decompress(pending, limit)
            except zlib.error as error:
                raise ValueError(f"The IMG resource failed decompression: {error}") from error
            output_size += len(unpacked)
            if output_size > total_size:
                raise ValueError("The IMG resource exceeds its declared memory sizes.")
            pending = decoder.unconsumed_tail
        if input_size >= input_limit and not decoder.eof:
            raise ValueError("The IMG resource exceeds its input limit.")

    if output_size != total_size:
        raise ValueError("The IMG resource does not match its declared memory sizes.")
    compressed_size = input_size - len(decoder.unused_data)
    end = start + compressed_size
    stream.seek(end)
    return {
        'name': f'resource_{offset:08X}.rsc',
        'original_name': None,
        'source_name_known': False,
        'offset': offset,
        'end': end,
        'size': end - offset,
        'stored_size': end - offset,
        'version': version,
        'flags': flags,
        'system_size': system_size,
        'graphics_size': graphics_size,
        'kind': get_resource_kind(version),
        'storage': 'zlib',
    }


#######################################################
def iter_img_entries(stream, max_resource_size=RESOURCE_LIMIT, errors=None):
    last_end = 0
    index = 0
    for offset in find_resource_offsets(stream):
        if offset < last_end:
            continue
        try:
            entry = read_resource_span(stream, offset, max_resource_size)
        except ValueError as error:
            if errors is not None:
                errors.append({'offset': offset, 'message': str(error)})
            continue
        entry['index'] = index
        index += 1
        last_end = entry['end']
        yield entry


#######################################################
def read_img(filepath, max_resource_size=RESOURCE_LIMIT):
    filepath = os.fspath(filepath)
    if not isinstance(max_resource_size, int) or max_resource_size < 256:
        raise ValueError("The IMG resource limit must be at least 256 bytes.")
    errors = []
    with open(filepath, 'rb') as stream:
        stream.seek(0, os.SEEK_END)
        source_size = stream.tell()
        entries = list(iter_img_entries(stream, max_resource_size, errors))
    warnings = [
        "The IMG directory is not decoded. Resource names are labels made from their file offsets."
    ]
    if not entries:
        warnings.append("No complete RSC5 resources were found in this file.")
    if errors:
        warnings.append(f"Rejected {len(errors)} resource candidate(s) that failed validation.")
    return {
        'source_path': filepath,
        'source_size': source_size,
        'entries': entries,
        'entry_count': len(entries),
        'errors': errors,
        'warnings': warnings,
        'directory_read': False,
        'recovery': True,
        'max_resource_size': max_resource_size,
    }


#######################################################
def read_img_entry(archive, entry):
    if isinstance(entry, int):
        if entry < 0 or entry >= len(archive['entries']):
            raise ValueError("The IMG entry index is outside the recovered entries.")
        entry = archive['entries'][entry]
    offset = entry['offset']
    size = entry['stored_size']
    if offset < 0 or size < 12 or offset + size > archive['source_size']:
        raise ValueError("The IMG entry falls outside its source file.")

    with open(archive['source_path'], 'rb') as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() != archive['source_size']:
            raise ValueError("The IMG file size changed after it was inspected.")
        stream.seek(offset)
        data = stream.read(size)
    if len(data) != size:
        raise ValueError("The IMG entry is cut short.")
    resource = read_resource_bytes(
        data,
        source_name=entry['name'],
        version=entry['version'],
        flags=entry['flags'],
        max_size=archive['max_resource_size'],
    )
    if resource['storage'] != 'zlib' or resource['stored_size'] != size:
        raise ValueError("The IMG entry no longer matches its validated resource span.")
    return data


#######################################################
def read_img_drawables(filepath, name_filter='', max_models=1, lod=0, errors=None):
    from .wdr import read_drawables

    if not isinstance(max_models, int) or not 1 <= max_models <= 100:
        raise ValueError("Choose a model limit between 1 and 100.")
    if lod not in range(4):
        raise ValueError("Choose detail level 0, 1, 2 or 3.")
    filepath = os.fspath(filepath)
    name_filter = name_filter.casefold()
    failures = errors if errors is not None else []
    found = 0
    with open(filepath, 'rb') as stream:
        for entry in iter_img_entries(stream, errors=failures):
            if entry['version'] not in (110, 112):
                continue
            try:
                stream.seek(entry['offset'])
                data = stream.read(entry['stored_size'])
                resource = read_resource_bytes(data, source_name=entry['name'])
                resource['source_path'] = filepath
                resource['source_offset'] = entry['offset']
                resource['source_name_known'] = False
                drawables = read_drawables(resource, name=entry['name'], lod=lod)
            except ValueError as error:
                failure = {'offset': entry['offset'], 'message': str(error)}
                failures.append(failure)
                continue
            for drawable in drawables:
                name = drawable.get('name', entry['name'])
                if name_filter and name_filter not in name.casefold() and name_filter not in entry['name'].casefold():
                    continue
                drawable['img_entry'] = dict(entry)
                found += 1
                yield drawable
                if found >= max_models:
                    return
    if found == 0:
        message = "No readable IV drawables matched this IMG and model name."
        if failures:
            first = failures[0]
            message += f" First rejected resource at 0x{first['offset']:X}: {first['message']}"
        raise ValueError(message)
