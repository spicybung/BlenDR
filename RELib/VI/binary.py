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

import math
import struct

try:
    from ...REutils.VI import rage_vi_helpers as reader
except ImportError:
    from REutils.VI import rage_vi_helpers as reader


SYSTEM_BASE = 0x50000000
GRAPHICS_BASE = 0x60000000
MEMORY_RANGE = 0x10000000


#######################################################

def check_range(data, offset, size, label="Data"):
    if offset < 0 or size < 0 or offset > len(data) - size:
        raise ValueError(
            f"{label} runs outside the file: offset 0x{offset:X}, "
            f"size {size}, available {len(data)} bytes."
        )


#######################################################
def read_bytes(data, offset, size, label="Data"):
    check_range(data, offset, size, label)
    return data[offset:offset + size]


#######################################################
def read_values(data, offset, layout, label="Data"):
    size = struct.calcsize(layout)
    check_range(data, offset, size, label)
    return reader.read_values(data, layout, offset, label)


#######################################################
def read_u8(data, offset, label="Byte"):
    return reader.read_u8(data, offset, label)


#######################################################
def read_u16(data, offset, label="Short"):
    return reader.read_u16(data, offset, label)


#######################################################
def read_u32(data, offset, label="Integer"):
    return reader.read_u32(data, offset, label)


#######################################################
def read_u64(data, offset, label="Pointer"):
    return reader.read_u64(data, offset, label)


#######################################################
def read_vector(data, offset, label="Vector"):
    values = read_values(data, offset, '<3f', label)
    if not all(math.isfinite(value) for value in values):
        raise ValueError(f"{label} contains an invalid coordinate at 0x{offset:X}.")
    return values


#######################################################
def read_bounds(data, offset, label="Bounds"):
    minimum = read_vector(data, offset, label)
    maximum = read_vector(data, offset + 16, label)
    if any(minimum[axis] > maximum[axis] for axis in range(3)):
        raise ValueError(f"{label} has its minimum above its maximum at 0x{offset:X}.")
    return minimum, maximum


#######################################################
def read_offset(value, data, base, size=1, allow_null=False, label="Pointer"):
    # // Check the memory region before converting the pointer to a buffer offset
    if value == 0 and allow_null:
        return None
    if not base <= value < base + MEMORY_RANGE:
        raise ValueError(f"{label} has the wrong memory address: 0x{value:X}.")
    offset = value - base
    check_range(data, offset, size, label)
    return offset


#######################################################
def read_system_offset(data, field, size=1, allow_null=False, label="System pointer"):
    value = read_u64(data, field, label)
    return read_offset(value, data, SYSTEM_BASE, size, allow_null, label)


#######################################################
def read_graphics_offset(system, graphics, field, size=1, label="Graphics pointer"):
    value = read_u64(system, field, label)
    return read_offset(value, graphics, GRAPHICS_BASE, size, False, label)


#######################################################
def read_string(data, offset, maximum=1024):
    read_bytes(data, offset, 1, "Name")
    end = data.find(b'\0', offset, min(offset + maximum, len(data)))
    if end == -1:
        raise ValueError(f"The name at 0x{offset:X} has no ending.")
    try:
        name = data[offset:end].decode('utf-8')
    except UnicodeDecodeError as error:
        raise ValueError(f"The name at 0x{offset:X} is not readable text.") from error
    if not name or any(ord(character) < 32 for character in name):
        raise ValueError(f"The name at 0x{offset:X} contains invalid characters.")
    return name
