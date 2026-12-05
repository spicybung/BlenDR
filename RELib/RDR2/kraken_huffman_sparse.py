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


#######################################################
def read_sparse_table(data):
    position = 0

    def read_bits(count):
        nonlocal position
        if count < 0 or count > len(data) * 8 - position:
            raise ValueError('The Kraken sparse Huffman table is incomplete.')
        value = 0
        for unused in range(count):
            value = (value << 1) | ((data[position // 8] >> (7 - position % 8)) & 1)
            position += 1
        return value

    if read_bits(2) != 0:
        raise ValueError('This is not a sparse Kraken Huffman table.')
    count = read_bits(8)
    if not count:
        raise ValueError('The Kraken sparse Huffman table is empty.')
    if count == 1:
        symbol = read_bits(8)
        return None, (position + 7) // 8, [symbol], symbol
    width = read_bits(3)
    if width > 4:
        raise ValueError('The Kraken sparse Huffman code width is invalid.')
    lengths = [0] * 256
    order = []
    for unused in range(count):
        symbol = read_bits(8)
        length = read_bits(width) + 1
        if lengths[symbol] or length > 11:
            raise ValueError('The Kraken sparse Huffman table is invalid.')
        lengths[symbol] = length
        order.append(symbol)
    if sum(1 << (11 - length) for length in lengths if length) != 2048:
        raise ValueError('The Kraken sparse Huffman table is incomplete or oversubscribed.')
    return lengths, (position + 7) // 8, order, None
