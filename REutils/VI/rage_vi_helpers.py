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


#######################################################
def read_values(source, layout, offset=None, label='Data'):
    size = struct.calcsize(layout)
    if offset is None:
        data = source.read(size)
        if len(data) != size:
            raise ValueError(f"{label} ends before {size} bytes could be read.")
        return struct.unpack(layout, data)
    if offset < 0 or offset > len(source) - size:
        raise ValueError(f"{label} runs outside the available data at 0x{offset:X}.")
    return struct.unpack_from(layout, source, offset)


#######################################################
def read_u8(source, offset=None, label='Byte'):
    return read_values(source, '<B', offset, label)[0]


#######################################################
def read_u16(source, offset=None, label='Short'):
    return read_values(source, '<H', offset, label)[0]


#######################################################
def read_u32(source, offset=None, label='Integer'):
    return read_values(source, '<I', offset, label)[0]


#######################################################
def read_u64(source, offset=None, label='Pointer'):
    return read_values(source, '<Q', offset, label)[0]


#######################################################
def read_f32(source, offset=None, label='Float'):
    return read_values(source, '<f', offset, label)[0]


#######################################################
def read_data_offset(source):
    # VI resource pointers are 64-bit; check the memory region before stripping it
    value = read_u64(source)
    if value == 0:
        return 0
    if not (0x50000000 <= value < 0x70000000):
        raise ValueError(f'The resource pointer has an invalid address: 0x{value:X}.')
    return value & 0x0FFFFFFF


#######################################################
def ubyte(source):
    return read_values(source, '<B')


#######################################################
def ushort(source):
    return read_values(source, '<H')


#######################################################
def ufloat(source):
    return read_values(source, '<f')


#######################################################
def read_indices(source):
    return (ushort(source)[0], ushort(source)[0], ushort(source)[0])


#######################################################
def jump_and_read_u32_at(stream, offset):
    stream.seek(offset)
    return read_u32(stream)


#######################################################
def read_u16_from_stream(self, stream):
    return read_u16(stream)


#######################################################
def read_u32_from_stream(self, stream):
    return read_u32(stream)


#######################################################
def jump_and_read_u16(self, stream, offset):
    stream.seek(offset + 12)
    return self.read_u16_from_stream(stream)


#######################################################
def jump_and_read_u32(self, stream, offset):
    stream.seek(offset + 12)
    return self.read_u32_from_stream(stream)
