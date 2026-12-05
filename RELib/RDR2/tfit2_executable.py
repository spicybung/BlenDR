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

import hashlib


EXECUTABLE_SHA256 = 'b56c9548f670654a9b73bf25def3cd73af12e269f6e47dba28a34079adaf465e'
TABLE_START = 0x3710350
MASK_START = 0x37083D0
IV_OFFSET = 0x3C74940
LOOKUP_ROUNDS = (0, 1, 4, 5, 6, 7, 8, 4, 8, 4, 7, 6, 5, 8, 4, 2, 3)
MASK_ROUNDS = (0, 1, 2, 3, 4, 5, 6, 7, 8, 7, 9, 10, 11, 12, 7, 13, 14)
CONTEXT_SIZE = 631952


#######################################################
def read_part(stream, offset, size):
    stream.seek(offset)
    data = stream.read(size)
    if len(data) != size:
        raise ValueError('The RDR2 executable is incomplete.')
    return data


#######################################################
def read_context_layout(stream):
    context = bytearray(read_part(stream, TABLE_START + 9 * 0x8000, 0x8000))
    for lookup, masks in zip(LOOKUP_ROUNDS, MASK_ROUNDS):
        context.extend(read_part(stream, TABLE_START + lookup * 0x8000, 0x8000))
        mask_base = MASK_START + masks * 0x880
        for block in range(16):
            pair = mask_base + (block // 2) * 0x110
            mask = pair + (block % 2) * 0x90
            xor = pair + 0x80 + (block % 2) * 8
            context.extend(read_part(stream, mask, 0x80))
            context.extend(read_part(stream, xor, 4))
            context.extend(bytes(4))
    context.extend(read_part(stream, TABLE_START + 10 * 0x8000, 0x400))
    context.extend(read_part(stream, TABLE_START + 10 * 0x8000 + 0x410, 0x1000))
    context.extend(read_part(stream, TABLE_START + 10 * 0x8000 + 0x400, 0x10))
    if len(context) != CONTEXT_SIZE:
        raise ValueError('The RDR2 executable context has an invalid size.')
    return bytes(context), read_part(stream, IV_OFFSET, 16)


#######################################################
def read_context_executable(filepath):
    with open(filepath, 'rb') as stream:
        digest = hashlib.sha256()
        while True:
            data = stream.read(1024 * 1024)
            if not data:
                break
            digest.update(data)
        if digest.hexdigest() != EXECUTABLE_SHA256:
            raise ValueError('This RDR2 executable version is not supported.')
        return read_context_layout(stream)
