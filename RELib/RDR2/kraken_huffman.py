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
def make_huffman_codes(lengths, symbol_order=None):
    if len(lengths) != 256:
        raise ValueError('The Kraken Huffman table must have 256 entries.')
    if any(not isinstance(length, int) or length < 0 or length > 11 for length in lengths):
        raise ValueError('The Kraken Huffman code lengths are invalid.')
    if sum(1 << (11 - length) for length in lengths if length) != 2048:
        raise ValueError('The Kraken Huffman table is incomplete or oversubscribed.')
    if symbol_order is None:
        symbol_order = [symbol for symbol, length in enumerate(lengths) if length]
    elif (any(not isinstance(symbol, int) or not 0 <= symbol < 256 or not lengths[symbol]
              for symbol in symbol_order) or len(set(symbol_order)) != len(symbol_order) or
          len(symbol_order) != sum(bool(length) for length in lengths)):
        raise ValueError('The Kraken Huffman symbol order is invalid.')
    pairs = sorted(((lengths[symbol], symbol) for symbol in symbol_order), key=lambda item: item[0])
    codes = {}
    code = 0
    previous_length = 0
    for length, symbol in pairs:
        code <<= length - previous_length
        reversed_code = 0
        value = code
        for unused in range(length):
            reversed_code = (reversed_code << 1) | (value & 1)
            value >>= 1
        codes[(length, reversed_code)] = symbol
        code += 1
        previous_length = length
    return codes


#######################################################
def decode_three_streams(data, output_size, codes):
    if len(data) < 2:
        raise ValueError('The Kraken Huffman streams are incomplete.')
    middle = 2 + int.from_bytes(data[:2], 'little')
    if middle > len(data):
        raise ValueError('The Kraken Huffman stream offset is invalid.')
    starts = (2, len(data) - 1, middle)
    positions = [0, 0, 0]
    output = bytearray()
    for index in range(output_size):
        stream = index % 3
        value = 0
        for bit in range(11):
            position = positions[stream]
            step = position // 8
            source = starts[stream] - step if stream == 1 else starts[stream] + step
            if source < 2 or source >= len(data) or (stream == 0 and source >= middle):
                raise ValueError('A Kraken Huffman stream is incomplete.')
            value |= ((data[source] >> (position % 8)) & 1) << bit
            positions[stream] += 1
            used_back = (positions[1] + 7) // 8
            used_middle = (positions[2] + 7) // 8
            if used_back + used_middle > len(data) - middle:
                raise ValueError('The Kraken Huffman streams overlap.')
            symbol = codes.get((bit + 1, value))
            if symbol is not None:
                output.append(symbol)
                break
        else:
            raise ValueError('A Kraken Huffman code is invalid.')
    if ((positions[0] + 7) // 8 != middle - 2 or
            (positions[1] + 7) // 8 + (positions[2] + 7) // 8 != len(data) - middle):
        raise ValueError('The Kraken Huffman streams have unused bytes.')
    return bytes(output)


#######################################################
# Decode the three or six byte streams in a Kraken Huffman array.
#######################################################
def decode_huffman(payload, output_size, table, offset, stream_count=3, symbol_order=None):
    if not isinstance(output_size, int) or not 0 <= output_size <= 262144:
        raise ValueError('The Kraken Huffman output size is invalid.')
    if not isinstance(offset, int) or offset < 0 or offset > len(payload):
        raise ValueError('The Kraken Huffman stream offset is invalid.')
    codes = make_huffman_codes(table, symbol_order)
    data = payload[offset:]
    if stream_count == 3:
        return decode_three_streams(data, output_size, codes)
    if stream_count != 6:
        raise ValueError('The Kraken Huffman stream count is not supported.')
    if len(data) < 3:
        raise ValueError('The Kraken Huffman group length is incomplete.')
    first_size = int.from_bytes(data[:3], 'little')
    if first_size > len(data) - 3:
        raise ValueError('The Kraken Huffman group length is invalid.')
    first_end = 3 + first_size
    first_count = (output_size + 1) // 2
    first = decode_three_streams(data[3:first_end], first_count, codes)
    second = decode_three_streams(data[first_end:], output_size - first_count, codes)
    return first + second
