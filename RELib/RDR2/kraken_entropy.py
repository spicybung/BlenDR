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

from .kraken_huffman import decode_huffman
from .kraken_huffman_sparse import read_sparse_table


#######################################################
class HuffmanBits:
    def __init__(self, data):
        self.data = data
        self.position = 0

    def read(self, count):
        if count < 0 or count > len(self.data) * 8 - self.position:
            raise ValueError('The Kraken Huffman table is incomplete.')
        value = 0
        for unused in range(count):
            current = self.data[self.position // 8]
            value = (value << 1) | ((current >> (7 - self.position % 8)) & 1)
            self.position += 1
        return value

    def unary(self):
        value = 0
        while self.read(1) == 0:
            value += 1
            if value > 255:
                raise ValueError('The Kraken Huffman table has an invalid value.')
        return value

    def bounded(self, count):
        width = (count - 1).bit_length()
        cutoff = (1 << width) - count
        value = self.read(width - 1)
        if value < cutoff:
            return value
        return (value << 1) + self.read(1) - cutoff


#######################################################
def read_huffman_table(data):
    bits = HuffmanBits(data)
    mode = bits.read(2)
    if mode == 1:
        return read_huffman_dense_table(bits)
    if mode != 2:
        raise ValueError('This Kraken Huffman table type is not supported yet.')
    extra_bits = bits.read(2)
    symbol_count = bits.read(8) + 1
    if symbol_count == 256:
        range_count = 0
    else:
        range_count = bits.bounded(2 * min(symbol_count, 257 - symbol_count))
    unary_values = [bits.unary() for unused in range(symbol_count + range_count)]
    deltas = [(value << extra_bits) | bits.read(extra_bits)
              for value in unary_values[:symbol_count]]
    lengths = []
    running = 30
    for value in deltas:
        change = -(value // 2) - 1 if value & 1 else value // 2
        length = (running >> 2) + change + 1
        if not 1 <= length <= 11:
            raise ValueError('The Kraken Huffman code length is invalid.')
        lengths.append(length)
        running += change
    ranges = unary_values[symbol_count:]
    range_index = 0
    next_symbol = 0
    if range_count & 1:
        width = ranges[range_index]
        range_index += 1
        if width >= 8:
            raise ValueError('The Kraken Huffman symbol range is invalid.')
        next_symbol = bits.read(width + 1) + (1 << (width + 1)) - 1
    symbols = []
    for unused in range(range_count // 2):
        width = ranges[range_index]
        gap_width = ranges[range_index + 1]
        range_index += 2
        if width >= 9 or gap_width >= 8:
            raise ValueError('The Kraken Huffman symbol range is invalid.')
        count = bits.read(width) + (1 << width)
        gap = bits.read(gap_width + 1) + (1 << (gap_width + 1)) - 1
        if next_symbol + count > 256 or len(symbols) + count >= symbol_count:
            raise ValueError('The Kraken Huffman symbol range exceeds its table.')
        symbols.extend(range(next_symbol, next_symbol + count))
        next_symbol += count + gap
    remaining = symbol_count - len(symbols)
    if next_symbol >= 256 or next_symbol + remaining > 256:
        raise ValueError('The Kraken Huffman symbol range exceeds its table.')
    symbols.extend(range(next_symbol, next_symbol + remaining))
    table = [0] * 256
    for symbol, length in zip(symbols, lengths):
        table[symbol] = length
    if sum(1 << (11 - length) for length in lengths) != 2048:
        raise ValueError('The Kraken Huffman code lengths do not form a complete table.')
    return table, (bits.position + 7) // 8


#######################################################
def read_huffman_dense_run(bits):
    leading = bits.unary()
    if leading > 7:
        raise ValueError('The Kraken Huffman run is too long.')
    return (1 << (leading + 1)) + bits.read(leading + 1) - 1


#######################################################
def read_huffman_dense_table(bits):
    extra_bits = bits.read(2)
    starts_with_symbols = bool(bits.read(1))
    table = [0] * 256
    symbol = 0
    count = 0
    average = 32
    while symbol < 256:
        if not starts_with_symbols:
            symbol += read_huffman_dense_run(bits)
            if symbol >= 256:
                break
        starts_with_symbols = False
        length = read_huffman_dense_run(bits)
        if length > 256 - symbol:
            raise ValueError('The Kraken Huffman symbol run is too long.')
        for unused in range(length):
            value = (bits.unary() << extra_bits) | bits.read(extra_bits)
            change = -(value // 2) - 1 if value & 1 else value // 2
            code_length = change + ((average + 2) >> 2)
            if not 1 <= code_length <= 11:
                raise ValueError('The Kraken Huffman code length is invalid.')
            average = code_length + ((3 * average + 2) >> 2)
            table[symbol] = code_length
            symbol += 1
            count += 1
    if symbol != 256 or count < 2:
        raise ValueError('The Kraken Huffman symbol runs are invalid.')
    if sum(1 << (11 - length) for length in table if length) != 2048:
        raise ValueError('The Kraken Huffman code lengths do not form a complete table.')
    return table, (bits.position + 7) // 8


#######################################################
def read_array_header(data, offset, maximum_output):
    if offset < 0 or maximum_output < 0 or offset > len(data) - 2:
        raise ValueError('The Kraken array header is incomplete.')
    start = offset
    first = data[offset]
    kind = (first >> 4) & 7
    short = bool(first & 128)
    if kind == 0:
        header_size = 2 if short else 3
        if offset + header_size > len(data):
            raise ValueError('The Kraken array header is incomplete.')
        value = int.from_bytes(data[offset:offset + header_size], 'big')
        if short:
            length = value & 4095
        else:
            if value > 262143:
                raise ValueError('The Kraken array header has invalid flags.')
            length = value
        stored_size = length
        output_size = length
    else:
        if kind > 5:
            raise ValueError('The Kraken array type is not supported.')
        header_size = 3 if short else 5
        if offset + header_size > len(data):
            raise ValueError('The Kraken array header is incomplete.')
        if short:
            value = int.from_bytes(data[offset:offset + header_size], 'big')
            stored_size = value & 1023
            output_size = stored_size + ((value >> 10) & 1023) + 1
        else:
            value = int.from_bytes(data[offset:offset + header_size], 'big')
            stored_size = value & 262143
            output_size = ((value >> 18) & 262143) + 1
            if stored_size >= output_size:
                raise ValueError('The Kraken array sizes are invalid.')
    offset += header_size
    if output_size > maximum_output:
        raise ValueError('The Kraken array exceeds its output limit.')
    if stored_size > len(data) - offset:
        raise ValueError('The Kraken array is incomplete.')
    return {'type': kind, 'stored_size': stored_size, 'output_size': output_size,
            'start': start, 'data_start': offset, 'end': offset + stored_size}


#######################################################
def decode_rle_array(data, output_size, depth):
    if not data:
        raise ValueError('The Kraken repeat array is empty.')
    if len(data) == 1:
        return bytes(data) * output_size
    if data[0] == 0:
        commands = bytes(data[1:])
    else:
        prefix, next_offset = decode_array(data, 0, 262144, depth + 1)
        commands = prefix + bytes(data[next_offset:])
        if len(commands) > 262144:
            raise ValueError('The Kraken repeat commands are too large.')
    front = 0
    back = len(commands)
    repeated = 0
    result = bytearray()
    while front < back:
        command = commands[back - 1]
        if command == 1:
            if back - front < 2:
                raise ValueError('The Kraken repeat value is missing.')
            repeated = commands[front]
            front += 1
            back -= 1
            continue
        if command == 0 or command >= 48:
            back -= 1
            literal_count = 15 - (command & 15)
            repeat_count = command >> 4
        else:
            if back - front < 2:
                raise ValueError('The Kraken repeat command is incomplete.')
            value = int.from_bytes(commands[back - 2:back], 'little')
            back -= 2
            if command >= 16:
                value -= 4096
                literal_count = value & 63
                repeat_count = value >> 6
            elif command >= 9:
                literal_count = 0
                repeat_count = (value - 2303) * 128
            else:
                literal_count = (value - 511) * 64
                repeat_count = 0
        if literal_count < 0 or repeat_count < 0 or literal_count > back - front:
            raise ValueError('The Kraken repeat command exceeds its input.')
        if literal_count + repeat_count > output_size - len(result):
            raise ValueError('The Kraken repeat command exceeds its output.')
        result.extend(commands[front:front + literal_count])
        front += literal_count
        result.extend(bytes((repeated,)) * repeat_count)
    if front != back or len(result) != output_size:
        raise ValueError('The Kraken repeat array has an invalid size.')
    return bytes(result)


#######################################################
def decode_array(data, offset, maximum_output, depth=0):
    if depth > 16:
        raise ValueError('The Kraken arrays are nested too deeply.')
    header = read_array_header(data, offset, maximum_output)
    start = header['data_start']
    end = header['end']
    if header['type'] == 0:
        return bytes(data[start:end]), end
    if header['type'] in (2, 4):
        payload = data[start:end]
        if not payload:
            raise ValueError('The Kraken Huffman array is empty.')
        symbol_order = None
        if payload[0] >> 6 == 0:
            lengths, stream_start, symbol_order, repeated = read_sparse_table(payload)
            if repeated is not None:
                if stream_start != len(payload):
                    raise ValueError('The Kraken Huffman array has unexpected trailing data.')
                return bytes((repeated,)) * header['output_size'], end
        else:
            lengths, stream_start = read_huffman_table(payload)
        stream_count = 3 if header['type'] == 2 else 6
        return decode_huffman(payload, header['output_size'], lengths, stream_start, stream_count, symbol_order), end
    if header['type'] == 3:
        return decode_rle_array(data[start:end], header['output_size'], depth), end
    raise ValueError('Kraken array type {} is not supported yet.'.format(header['type']))
