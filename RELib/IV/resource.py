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


#######################################################

def get_system_size(flags):  # Thanks to Utopiadeferred for memory size functions
    return (flags & 0x7FF) << (((flags >> 11) & 15) + 8)


#######################################################
def get_graphics_size(flags):
    return ((flags >> 15) & 0x7FF) << (((flags >> 26) & 15) + 8)


#######################################################
def has_zlib_header(data):
    if len(data) < 2:
        return False
    method, flags = data[0], data[1]
    return method & 15 == 8 and method >> 4 <= 7 and (method * 256 + flags) % 31 == 0


#######################################################
def read_resource_bytes(data, source_name='', version=None, flags=None, max_size=RESOURCE_LIMIT):
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError("The IV resource reader needs file bytes.")
    if not isinstance(max_size, int) or max_size < 256:
        raise ValueError("The resource limit must be at least 256 bytes.")
    if len(data) > max_size + max_size // 100 + 65536:
        raise ValueError("The IV resource file exceeds the size limit.")

    data = bytes(data)
    header_size = 0
    header = None
    # Read RSC Header
    if data[:3] == b'RSC':
        if len(data) < 12:
            raise ValueError("The IV resource header is cut short.")
        if data[:4] != b'RSC\x05':
            raise ValueError("This reader supports the IV RSC5 resource header.")
        stored_version, stored_flags = struct.unpack_from('<II', data, 4)
        if version is not None and version != stored_version:
            raise ValueError("The supplied version disagrees with the resource header.")
        if flags is not None and flags != stored_flags:
            raise ValueError("The supplied flags disagree with the resource header.")
        version = stored_version
        flags = stored_flags
        header_size = 12
        header = {'magic': 'RSC5', 'version': version, 'flags': flags}
    elif version is None or flags is None:
        raise ValueError("A headerless IMG resource needs its original version and memory flags.")

    if not isinstance(version, int) or not 0 <= version <= 0xFFFFFFFF:
        raise ValueError("The IV resource version is invalid.")
    if not isinstance(flags, int) or not 0 <= flags <= 0xFFFFFFFF:
        raise ValueError("The IV resource memory flags are invalid.")
    system_size = get_system_size(flags)
    graphics_size = get_graphics_size(flags)
    total_size = system_size + graphics_size
    if system_size == 0 or total_size > max_size:
        raise ValueError("The IV resource memory sizes are empty or exceed the size limit.")

    # Read CPU data
    payload = data[header_size:]
    if has_zlib_header(payload):
        # Decompress CPU data
        decoder = zlib.decompressobj()
        try:
            unpacked = decoder.decompress(payload, total_size + 1)
        except zlib.error as error:
            raise ValueError(f"The IV resource could not be decompressed: {error}") from error
        if len(unpacked) > total_size or decoder.unconsumed_tail:
            raise ValueError("The decompressed IV resource exceeds its declared memory sizes.")
        if not decoder.eof:
            raise ValueError("The compressed IV resource is cut short.")
        if len(unpacked) != total_size:
            raise ValueError("The decompressed IV resource does not match its declared memory sizes.")
        padding = decoder.unused_data
        if len(padding) > 2047 or any(padding):
            raise ValueError("There is unexpected data after the compressed IV resource.")
        stored_size = header_size + len(payload) - len(padding)
        storage = 'zlib'
    else:
        if len(payload) != total_size:
            raise ValueError("The IV resource has neither a valid zlib stream nor its exact raw memory size.")
        unpacked = payload
        stored_size = len(data)
        storage = 'raw'

    return {
        'system_data': unpacked[:system_size],
        'graphics_data': unpacked[system_size:],
        'system_size': system_size,
        'graphics_size': graphics_size,
        'version': version,
        'flags': flags,
        'header': header,
        'storage': storage,
        'stored_size': stored_size,
        'source_path': os.fspath(source_name),
        'source_offset': 0,
    }


#######################################################
def read_resource(filepath, max_size=RESOURCE_LIMIT):
    filepath = os.fspath(filepath)
    limit = max_size + max_size // 100 + 65536
    with open(filepath, 'rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The IV resource file exceeds the size limit.")
    return read_resource_bytes(data, source_name=filepath, max_size=max_size)


#######################################################

def read_bytes(data, offset, size, label='Data'):
    if offset < 0 or size < 0 or offset > len(data) or size > len(data) - offset:
        raise ValueError(f"{label} falls outside its resource memory.")
    return data[offset:offset + size]


#######################################################
def read_value(data, offset, format_string, label='Data'):
    size = struct.calcsize(format_string)
    read_bytes(data, offset, size, label)
    return struct.unpack_from(format_string, data, offset)[0]


#######################################################
def read_u16(data, offset, label='16-bit value'):
    return read_value(data, offset, '<H', label)


#######################################################
def read_u32(data, offset, label='32-bit value'):
    return read_value(data, offset, '<I', label)


#######################################################
def read_system_offset(system, field, size=1, allow_null=False, label='System pointer'):
    pointer = read_u32(system, field, label)
    if pointer == 0 and allow_null:
        return None
    if pointer >> 28 != 5:
        raise ValueError(f"{label} does not point into system memory.")
    offset = pointer - SYSTEM_BASE
    read_bytes(system, offset, size, label)
    return offset


#######################################################
def read_pointer_data(resource, pointer, size, label='Buffer'):
    region = pointer >> 28
    if region == 5:
        data = resource['system_data']
        offset = pointer - SYSTEM_BASE
    elif region == 6:
        data = resource['graphics_data']
        offset = pointer - GRAPHICS_BASE
    else:
        raise ValueError(f"{label} has an unsupported memory pointer.")
    return read_bytes(data, offset, size, label)
