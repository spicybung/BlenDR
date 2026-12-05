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


SYSTEM_BASE = 0x50000000
GRAPHICS_BASE = 0x60000000
RESOURCE_LIMIT = 256 * 1024 * 1024
READ_SIZE = 64 * 1024

#######################################################

def check_limit(max_size):
    if not isinstance(max_size, int) or max_size < 16:
        raise ValueError("The resource size limit must be at least 16 bytes.")


#######################################################
def read_exact(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("The resource ends before all of its data is present.")
    return data


#######################################################
def get_page_sizes(size):
    if size < 0 or size % 16:
        raise ValueError("The resource size must be a multiple of 16 bytes.")

    sizes = []
    large_size = size & ~0xFFFF
    small_size = size & 0xFFFF
    if large_size:
        sizes.append(large_size)
    if small_size:
        sizes.append(small_size)
    return sizes


#######################################################
def read_page_counts(system_data, allow_partial=False):
    if len(system_data) < 16:
        raise ValueError("There is not enough data for the resource header.")

    # // The page list pointer is relative to the system memory address range
    page_pointer = struct.unpack_from('<Q', system_data, 8)[0]
    if not SYSTEM_BASE <= page_pointer < GRAPHICS_BASE:
        raise ValueError("The resource page list does not point into system data.")

    page_offset = page_pointer - SYSTEM_BASE
    if page_offset + 16 > len(system_data):
        if allow_partial:
            return None
        raise ValueError("The resource page list is outside the system data.")

    system_pages = system_data[page_offset + 8]
    graphics_pages = system_data[page_offset + 9]
    if system_pages not in (1, 2) or graphics_pages not in (0, 1, 2):
        raise ValueError("This resource uses a page layout we have not confirmed yet.")

    page_list_end = page_offset + 16 + 8 * (system_pages + graphics_pages)
    if page_list_end > len(system_data):
        if allow_partial:
            return None
        raise ValueError("The resource page list is cut short.")

    return {
        'page_offset': page_offset,
        'system_pages': system_pages,
        'graphics_pages': graphics_pages,
    }


#######################################################
def check_resource_pages(system_data, graphics_data):
    page_counts = read_page_counts(system_data)
    system_sizes = get_page_sizes(len(system_data))
    graphics_sizes = get_page_sizes(len(graphics_data))

    if len(system_sizes) != page_counts['system_pages']:
        raise ValueError("The system size does not match its page list.")
    if len(graphics_sizes) != page_counts['graphics_pages']:
        raise ValueError("The graphics size does not match its page list.")
    return page_counts


#######################################################
def read_zlib_page(stream, offset, max_size=RESOURCE_LIMIT):
    check_limit(max_size)
    if offset < 0:
        raise ValueError("The resource offset cannot be negative.")

    stream.seek(offset)
    decoder = zlib.decompressobj()
    output = bytearray()
    compressed_size = 0
    input_limit = max_size + max_size // 100 + READ_SIZE

    while not decoder.eof:
        chunk = stream.read(min(READ_SIZE, input_limit - compressed_size))
        if not chunk:
            raise ValueError("The compressed page is cut short or exceeds the size limit.")

        compressed_size += len(chunk)
        try:
            output.extend(decoder.decompress(chunk, max_size - len(output) + 1))
        except zlib.error as error:
            raise ValueError(f"The compressed page could not be read: {error}") from error

        if len(output) > max_size:
            raise ValueError("The decompressed page exceeds the resource size limit.")
        if decoder.unconsumed_tail:
            raise ValueError("The decompressed page exceeds the resource size limit.")
        if compressed_size >= input_limit and not decoder.eof:
            raise ValueError("The compressed page exceeds the resource size limit.")

    # // Leave the stream at the end of this page, before the following padding
    compressed_size -= len(decoder.unused_data)
    page_end = offset + compressed_size
    stream.seek(page_end)
    if not output or len(output) % 16:
        raise ValueError("The decompressed page has an unsupported size.")

    return bytes(output), {
        'offset': offset,
        'end': page_end,
        'compressed_size': compressed_size,
        'size': len(output),
    }


#######################################################
def read_next_page(stream, previous_end, max_size):
    # // Compressed pages begin on a 16-byte boundary
    next_offset = (previous_end + 15) & ~15
    stream.seek(previous_end)
    padding = read_exact(stream, next_offset - previous_end)
    if any(padding):
        raise ValueError("There is unexpected data between the compressed pages.")
    return read_zlib_page(stream, next_offset, max_size)


#######################################################
def read_archive_resource(stream, offset=0, max_size=RESOURCE_LIMIT):
    check_limit(max_size)
    first_data, first_block = read_zlib_page(stream, offset, max_size)
    system_parts = [first_data]
    blocks = [first_block]
    total_size = len(first_data)
    page_counts = read_page_counts(first_data, allow_partial=True)

    # The page list can sit in the second system page.
    if page_counts is None or page_counts['system_pages'] == 2:
        if total_size >= max_size:
            raise ValueError("The resource exceeds the size limit.")
        next_data, next_block = read_next_page(stream, blocks[-1]['end'], max_size - total_size)
        system_parts.append(next_data)
        blocks.append(next_block)
        total_size += len(next_data)
        page_counts = read_page_counts(b''.join(system_parts))

    if page_counts['system_pages'] != len(system_parts):
        raise ValueError("The page list disagrees with the system pages we read.")

    system_data = b''.join(system_parts)
    if [len(part) for part in system_parts] != get_page_sizes(len(system_data)):
        raise ValueError("The system pages do not match the confirmed size layout.")

    graphics_parts = []
    for page_number in range(page_counts['graphics_pages']):
        if total_size >= max_size:
            raise ValueError("The resource exceeds the size limit.")
        next_data, next_block = read_next_page(stream, blocks[-1]['end'], max_size - total_size)
        graphics_parts.append(next_data)
        blocks.append(next_block)
        total_size += len(next_data)

    graphics_data = b''.join(graphics_parts)
    if [len(part) for part in graphics_parts] != get_page_sizes(len(graphics_data)):
        raise ValueError("The graphics pages do not match the confirmed size layout.")
    check_resource_pages(system_data, graphics_data)

    for page_number, block in enumerate(blocks):
        block['section'] = 'system' if page_number < len(system_parts) else 'graphics'
        block['page'] = page_number if block['section'] == 'system' else page_number - len(system_parts)

    return {
        'system_data': system_data,
        'graphics_data': graphics_data,
        'source_path': str(getattr(stream, 'name', '')),
        'source_offset': offset,
        'source_end': blocks[-1]['end'],
        'blocks': blocks,
        'header': None,
        'storage': 'archive_pages',
        'page_counts': page_counts,
    }


#######################################################
def read_rsc8_header(header, max_size=RESOURCE_LIMIT):
    check_limit(max_size)
    if len(header) != 16 or header[:4] != b'RSC8':
        raise ValueError("This is not a complete RSC8 header.")

    control, system_flags, graphics_flags = struct.unpack_from('<III', header, 4)
    # // The observed RSC8 version is split between the two flag words
    version = ((system_flags & 15) << 4) | (graphics_flags & 15)
    if control != (0x1F00 | version):
        raise ValueError("This RSC8 header uses flags we have not confirmed yet.")

    system_size = system_flags & 0x7FFFFFF0
    graphics_size = graphics_flags & 0xFFFFFFF0
    if system_size == 0 or system_size + graphics_size > max_size:
        raise ValueError("The RSC8 memory sizes are empty or exceed the size limit.")

    return {
        'version': version,
        'control': control,
        'system_flags': system_flags,
        'graphics_flags': graphics_flags,
        'system_size': system_size,
        'graphics_size': graphics_size,
    }


#######################################################
def has_zlib_header(data):
    if len(data) < 2:
        return False
    method, flags = data[:2]
    return (method & 15) == 8 and method >> 4 <= 7 and (method * 256 + flags) % 31 == 0


#######################################################
def read_rsc8_resource(stream, offset=0, max_size=RESOURCE_LIMIT):
    stream.seek(offset)
    header = read_exact(stream, 16)
    sizes = read_rsc8_header(header, max_size)
    data_offset = offset + 16
    stream.seek(0, os.SEEK_END)
    file_end = stream.tell()
    expected_size = sizes['system_size'] + sizes['graphics_size']
    stream.seek(data_offset)
    compressed = has_zlib_header(stream.read(2))

    # A zlib page still needs its checksum checked when both sizes happen to match.
    if not compressed:
        if file_end - data_offset != expected_size:
            raise ValueError(
                "The RSC8 body is neither a complete raw resource nor supported zlib pages."
            )
        stream.seek(data_offset)
        system_data = read_exact(stream, sizes['system_size'])
        graphics_data = read_exact(stream, sizes['graphics_size'])
        page_counts = check_resource_pages(system_data, graphics_data)
        result = {
            'system_data': system_data,
            'graphics_data': graphics_data,
            'source_path': str(getattr(stream, 'name', '')),
            'source_offset': offset,
            'source_end': file_end,
            'blocks': [],
            'header': header,
            'storage': 'rsc8_raw',
            'page_counts': page_counts,
        }
    else:
        result = read_archive_resource(stream, data_offset, max_size)
        if len(result['system_data']) != sizes['system_size']:
            raise ValueError("The RSC8 system size does not match the data.")
        if len(result['graphics_data']) != sizes['graphics_size']:
            raise ValueError("The RSC8 graphics size does not match the data.")
        remaining_size = file_end - result['source_end']
        if remaining_size < 0 or remaining_size > 15:
            raise ValueError("There is unexpected data after the RSC8 resource.")
        stream.seek(result['source_end'])
        if any(read_exact(stream, remaining_size)):
            raise ValueError("There is unexpected data after the RSC8 resource.")
        result['storage'] = 'rsc8_pages'
        result['header'] = header
        result['source_offset'] = offset

    result['rsc8'] = sizes
    return result


#######################################################
def read_resource_stream(stream, offset=0, max_size=RESOURCE_LIMIT):
    check_limit(max_size)
    if not isinstance(offset, int) or offset < 0:
        raise ValueError("The resource offset must be a nonnegative integer.")

    stream.seek(offset)
    magic = stream.read(4)
    if magic == b'RSC8':
        return read_rsc8_resource(stream, offset, max_size)
    return read_archive_resource(stream, offset, max_size)


#######################################################
def read_resource(filepath, graphics_path='', offset=0, max_size=RESOURCE_LIMIT):
    check_limit(max_size)
    filepath = os.fspath(filepath)
    is_system_file = filepath.lower().endswith('.system.bin')

    if graphics_path or is_system_file:
        if offset:
            raise ValueError("Separate system and graphics files must start at offset zero.")
        if not graphics_path:
            graphics_path = filepath[:-len('.system.bin')] + '.graphics.bin'
        graphics_path = os.fspath(graphics_path)
        if os.path.abspath(filepath) == os.path.abspath(graphics_path):
            raise ValueError("Choose different files for system and graphics data.")
        system_size = os.path.getsize(filepath)
        graphics_size = os.path.getsize(graphics_path)
        if system_size + graphics_size > max_size:
            raise ValueError("The resource exceeds the size limit.")

        with open(filepath, 'rb') as system_file:
            system_data = read_exact(system_file, system_size)
        with open(graphics_path, 'rb') as graphics_file:
            graphics_data = read_exact(graphics_file, graphics_size)
        page_counts = check_resource_pages(system_data, graphics_data)
        return {
            'system_data': system_data,
            'graphics_data': graphics_data,
            'source_path': filepath,
            'graphics_path': graphics_path,
            'source_offset': 0,
            'source_end': system_size,
            'blocks': [],
            'header': None,
            'storage': 'separate_buffers',
            'page_counts': page_counts,
        }

    with open(filepath, 'rb') as stream:
        result = read_resource_stream(stream, offset, max_size)
    result['source_path'] = filepath
    return result
