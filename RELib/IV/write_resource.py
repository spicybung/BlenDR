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

import struct
import zlib

from .resource import GRAPHICS_BASE, RESOURCE_LIMIT, SYSTEM_BASE


#######################################################
# Keep pointers in their own memory regions.
#######################################################
class ResourcePage:
    def __init__(self, base, initial_size=0):
        if base not in (SYSTEM_BASE, GRAPHICS_BASE):
            raise ValueError('The resource page type is invalid.')
        if not 0 <= initial_size < 0x10000000:
            raise ValueError('The initial resource page size is invalid.')
        self.base = base
        self.data = bytearray(initial_size)

    def allocate(self, size, alignment=16):
        if not isinstance(size, int) or size < 0:
            raise ValueError('The resource allocation size is invalid.')
        if not isinstance(alignment, int) or alignment < 1 or alignment & (alignment - 1):
            raise ValueError('The resource alignment must be a power of two.')
        offset = (len(self.data) + alignment - 1) & ~(alignment - 1)
        end = offset + size
        if end > 0x10000000:
            raise ValueError('The resource page exceeds its pointer range.')
        self.data.extend(bytes(end - len(self.data)))
        return self.base + offset

    def offset(self, pointer, size=0):
        offset = pointer - self.base
        if size < 0 or offset < 0 or offset > len(self.data) or size > len(self.data) - offset:
            raise ValueError('A write falls outside its resource page.')
        return offset

    def write(self, pointer, values):
        values = bytes(values)
        offset = self.offset(pointer, len(values))
        self.data[offset:offset + len(values)] = values

    def pack(self, pointer, pattern, *values):
        self.write(pointer, struct.pack(pattern, *values))


#######################################################
# Encode the two memory sizes without changing their contents.
#######################################################
def encode_page_size(size):
    if not isinstance(size, int) or size < 0 or size > 0x0FFFFFFF:
        raise ValueError('The resource page size is invalid.')
    if size == 0:
        return 0, 0, 0
    best = None
    for shift in range(16):
        page = 256 << shift
        count = (size + page - 1) // page
        if count <= 0x7FF:
            candidate = (count * page, shift, count)
            if best is None or candidate < best:
                best = candidate
    if best is None:
        raise ValueError('The resource page is too large to encode.')
    padded_size, shift, count = best
    return count, shift, padded_size


#######################################################
def make_resource(system_page, graphics_page, version=110, resource_flags=0xC0000000):
    if system_page.base != SYSTEM_BASE or graphics_page.base != GRAPHICS_BASE:
        raise ValueError('The resource pages are in the wrong order.')
    if not isinstance(version, int) or not 0 <= version <= 0xFFFFFFFF:
        raise ValueError('The resource version is invalid.')
    if not len(system_page.data):
        raise ValueError('The system page cannot be empty.')
    system_count, system_shift, system_size = encode_page_size(len(system_page.data))
    graphics_count, graphics_shift, graphics_size = encode_page_size(len(graphics_page.data))
    if system_size + graphics_size > RESOURCE_LIMIT:
        raise ValueError('The resource exceeds the supported memory size.')
    flags = ((resource_flags & 0xC0000000) | system_count | (system_shift << 11) |
             (graphics_count << 15) | (graphics_shift << 26))
    system_data = bytes(system_page.data) + bytes(system_size - len(system_page.data))
    graphics_data = bytes(graphics_page.data) + bytes(graphics_size - len(graphics_page.data))
    return struct.pack('<4sII', b'RSC\x05', version, flags) + zlib.compress(system_data + graphics_data)
