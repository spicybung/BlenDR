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

from .resource import MAX_RESOURCE_SIZE, read_resource_bytes, read_resource_header

MAGIC = b'8FPR'
HEADER_SIZE = 16
SIGNATURE_SIZE = 256
ENTRY_SIZE = 24
MAX_ENTRIES = 1000000
MAX_ARCHIVE_DEPTH = 16
MODEL_EXTENSIONS = {0: '.rpf', 2: '.ydr', 3: '.yft', 4: '.ydd', 5: '.ytd'}


#######################################################
# Read one archive header without modifying the archive.
#######################################################
def read_header(stream, offset=0, end=None):
    if end is None:
        end = os.fstat(stream.fileno()).st_size
    if offset < 0 or end < offset or end - offset < HEADER_SIZE:
        raise ValueError('The RPF8 archive header is incomplete.')
    stream.seek(offset)
    data = stream.read(HEADER_SIZE)
    if len(data) != HEADER_SIZE:
        raise ValueError('The RPF8 archive header is incomplete.')
    magic, count, names_size, tag, platform = struct.unpack('<4sIIHH', data)
    if magic != MAGIC:
        raise ValueError('This is not a supported little-endian RPF8 archive.')
    if count > MAX_ENTRIES:
        raise ValueError('The RPF8 archive has too many directory entries.')
    table_start = offset + HEADER_SIZE + SIGNATURE_SIZE
    table_size = count * ENTRY_SIZE
    if table_start > end or table_size > end - table_start:
        raise ValueError('The RPF8 directory is incomplete.')
    if names_size > end - table_start - table_size:
        raise ValueError('The RPF8 name area is larger than the archive.')
    return {'offset': offset, 'end': end, 'entry_count': count,
            'names_size': names_size, 'directory_tag': tag, 'platform': platform,
            'directory_offset': table_start, 'directory_size': table_size,
            'directory_encrypted': tag != 0xFF}


#######################################################
# Read clear directory entries as named hashes and checked byte ranges.
#######################################################
def read_directory(stream, header):
    if header['directory_encrypted']:
        raise ValueError('The RPF8 directory is encrypted and cannot yet be read by BlenDR.')
    stream.seek(header['directory_offset'])
    data = stream.read(header['directory_size'])
    if len(data) != header['directory_size']:
        raise ValueError('The RPF8 directory is incomplete.')
    entries = []
    archive_size = header['end'] - header['offset']
    minimum = header['directory_offset'] + header['directory_size'] - header['offset']
    for index in range(header['entry_count']):
        first, second, third = struct.unpack_from('<QQQ', data, index * ENTRY_SIZE)
        relative_offset = ((second >> 28) & 0x7FFFFFFF) << 4
        stored_size = (second & 0x0FFFFFFF) << 4
        if relative_offset > archive_size or stored_size > archive_size - relative_offset:
            raise ValueError('RPF8 entry {} is outside the archive.'.format(index))
        if stored_size and relative_offset < minimum:
            raise ValueError('RPF8 entry {} overlaps the directory.'.format(index))
        extension = (first >> 48) & 0xFF
        resource = bool((first >> 56) & 1)
        system_size = third & 0xFFFFFFF0 if resource else 0
        graphics_size = (third >> 32) & 0xFFFFFFF0 if resource else 0
        entries.append({'index': index, 'name_hash': first & 0xFFFFFFFF,
                        'encryption_config': (first >> 32) & 0xFF,
                        'encryption_key': (first >> 40) & 0xFF,
                        'extension_id': extension,
                        'extension': MODEL_EXTENSIONS.get(extension, ''),
                        'resource': resource, 'signed': bool((first >> 57) & 1),
                        'offset': header['offset'] + relative_offset,
                        'stored_size': stored_size, 'compression': (second >> 59) & 31,
                        'system_size': system_size, 'graphics_size': graphics_size,
                        'size': system_size + graphics_size if resource else third})
    return entries


#######################################################
# Read entries in readable child archives without leaving their byte ranges.
#######################################################
def read_archive_tree(stream, header, max_depth=MAX_ARCHIVE_DEPTH, max_entries=MAX_ENTRIES):
    if max_depth < 0 or max_entries < 1:
        raise ValueError('Invalid RPF8 archive traversal limit.')
    entries = []
    warnings = []
    pending = [(header, '', 0)]
    seen = set()
    total = 0
    while pending:
        current, path, depth = pending.pop()
        location = (current['offset'], current['end'])
        if location in seen:
            warnings.append('{}: Archive was already visited.'.format(path or 'Archive'))
            continue
        seen.add(location)
        try:
            if current['entry_count'] > max_entries - total:
                raise ValueError('The archive entry limit was reached.')
            directory = read_directory(stream, current)
        except ValueError as error:
            if depth == 0:
                raise
            warnings.append('{}: {}'.format(path, error))
            continue
        total += len(directory)
        children = []
        for entry in directory:
            entry['archive_path'] = path
            entry['archive_depth'] = depth
            entries.append(entry)
            if entry['extension'] != '.rpf' or entry['resource']:
                continue
            child_name = '{:08X}.rpf'.format(entry['name_hash'])
            child_path = path + '/' + child_name if path else child_name
            try:
                if depth >= max_depth:
                    raise ValueError('The archive nesting limit was reached.')
                if entry['signed']:
                    raise ValueError('Signed nested archives are not supported.')
                if entry['encryption_key'] != 0xFF:
                    raise ValueError('This nested archive is encrypted.')
                if entry['compression'] != 0:
                    raise ValueError('Compressed nested archives are not supported.')
                child = read_header(stream, entry['offset'], entry['offset'] + entry['stored_size'])
                children.append((child, child_path, depth + 1))
            except (OSError, ValueError) as error:
                warnings.append('{}: {}'.format(child_path, error))
        pending.extend(reversed(children))
    return entries, warnings


#######################################################
# Find possible aligned RPF8 headers without treating their contents as files.
#######################################################
def find_archive_headers(stream, file_size, block_size=8 * 1024 * 1024):
    if block_size < HEADER_SIZE:
        raise ValueError('The archive scan block is too small.')
    headers = []
    position = 0
    overlap = b''
    while position < file_size:
        stream.seek(position)
        chunk = stream.read(min(block_size, file_size - position))
        if not chunk:
            break
        data = overlap + chunk
        base = position - len(overlap)
        start = 0
        while True:
            index = data.find(MAGIC, start)
            if index < 0:
                break
            offset = base + index
            start = index + 1
            if offset == 0 or offset % 16 or index + HEADER_SIZE > len(data):
                continue
            _, count, names_size, tag, platform = struct.unpack_from('<4sIIHH', data, index)
            remaining = file_size - offset
            if (platform != 0x79 or count > MAX_ENTRIES or tag > 0xFF or
                    remaining < HEADER_SIZE + SIGNATURE_SIZE + count * ENTRY_SIZE or
                    names_size > remaining - HEADER_SIZE - SIGNATURE_SIZE - count * ENTRY_SIZE):
                continue
            headers.append({'offset': offset, 'entry_count': count, 'names_size': names_size,
                            'directory_tag': tag, 'platform': platform,
                            'directory_encrypted': tag != 0xFF})
        position += len(chunk)
        overlap = data[-(HEADER_SIZE - 1):]
    return headers


#######################################################
def inspect_archive(filepath, find_nested=False):
    path = os.fspath(filepath)
    with open(path, 'rb') as stream:
        size = os.fstat(stream.fileno()).st_size
        header = read_header(stream, 0, size)
        entries = [] if header['directory_encrypted'] else read_directory(stream, header)
        nested = find_archive_headers(stream, size) if find_nested else []
    return {'source_path': path, 'file_size': size, 'header': header,
            'entries': entries, 'possible_headers': nested}


#######################################################
# Read one clear resource directly from its archive.
#######################################################
def read_archive_resource(stream, entry, source_path='', independent_kraken=False):
    if not entry['resource']:
        raise ValueError('This archive entry is not a resource.')
    if entry['encryption_key'] != 0xFF:
        raise ValueError('This archive resource is encrypted.')
    if entry['signed']:
        raise ValueError('Signed archive resources are not supported.')
    if entry['compression'] not in (0, 1, 2):
        raise ValueError('Archive resource compression {} is not supported.'.format(entry['compression']))
    if entry['size'] > MAX_RESOURCE_SIZE or entry['stored_size'] > MAX_RESOURCE_SIZE + 32:
        raise ValueError('The archive resource is too large to read.')
    stream.seek(entry['offset'])
    data = stream.read(entry['stored_size'])
    if len(data) != entry['stored_size']:
        raise ValueError('The archive resource is incomplete.')
    header = read_resource_header(data)
    if (header['system_size'] != entry['system_size'] or
            header['graphics_size'] != entry['graphics_size'] or
            (header['compression_code'] + 1) % 32 != entry['compression'] or
            header['encryption_key_id'] != entry['encryption_key'] or
            header['encryption_config'] != entry['encryption_config'] or
            header['signature_type']):
        raise ValueError('The archive directory and resource header do not match.')
    return read_resource_bytes(data, source_path, independent_kraken=independent_kraken)
