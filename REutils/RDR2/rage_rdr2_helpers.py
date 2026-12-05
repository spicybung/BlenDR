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

try:
    from ...RELib.RDR2.resource import read_pointer
except ImportError:
    from RELib.RDR2.resource import read_pointer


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
def read_resource_value(resource, address, layout):
    # RDR2 drawable pointers can refer to either resource memory region
    size = struct.calcsize(layout)
    data = read_pointer(resource, address, size)
    return read_values(data, layout, 0, 'Resource data')[0]


#######################################################
def read_resource_address(resource, address):
    return read_resource_value(resource, address, '<Q')
