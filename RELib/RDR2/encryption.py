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


CONTEXT_SIZE = 631952
KEY_SIZE = 288
BLOCK_SIZE = 16


#######################################################
def read_tfit_context(data):
    if len(data) != CONTEXT_SIZE:
        raise ValueError('The RDR2 cipher context has an invalid size.')
    position = 0
    initial = []
    for unused in range(16):
        initial.append(struct.unpack_from('<256Q', data, position))
        position += 2048
    rounds = []
    for unused in range(17):
        lookup = struct.unpack_from('<4096Q', data, position)
        position += 32768
        masks = []
        xors = []
        for block in range(16):
            masks.append(struct.unpack_from('<16Q', data, position))
            xors.append(struct.unpack_from('<I', data, position + 128)[0])
            position += 136
        if any(value >= 4096 for value in xors):
            raise ValueError('The RDR2 cipher context has an invalid table index.')
        rounds.append((lookup, masks, xors))
    final_masks = []
    for unused in range(16):
        final_masks.append(struct.unpack_from('<8Q', data, position))
        position += 64
    final_tables = []
    for unused in range(16):
        final_tables.append(bytes(data[position:position + 256]))
        position += 256
    final_xors = bytes(data[position:position + 16])
    return initial, rounds, final_masks, final_tables, final_xors


#######################################################
def parity(value):
    value ^= value >> 4
    value ^= value >> 2
    value ^= value >> 1
    return value & 1


#######################################################
def masked_bits(values, masks, count):
    result = 0
    for bit in range(count):
        column = 0
        for value, mask in zip(values, masks):
            column ^= value & ((mask >> (bit * 8)) & 255)
        result |= parity(column) << bit
    return result


#######################################################
def decrypt_tfit_block(block, key_words, context):
    if len(block) != BLOCK_SIZE or len(key_words) != 36:
        raise ValueError('The RDR2 cipher block or key has an invalid size.')
    initial, rounds, final_masks, final_tables, final_xors = context
    halves = []
    for side in range(2):
        value = 0
        for column in range(8):
            index = side * 8 + column
            value ^= initial[index][block[index]]
        halves.append(value)
    state = struct.pack('<2Q', *halves)
    cross = (0, 1, 1, 0, 0, 0, 1, 1, 1, 0, 0, 1, 1, 1, 0, 0)
    for round_index, (lookup, masks, xors) in enumerate(rounds):
        inputs = (state[:8][::-1], state[8:][::-1])
        outputs = [key_words[(round_index + 1) * 2], key_words[(round_index + 1) * 2 + 1]]
        for lane in range(16):
            side = lane // 8 if round_index in (0, 1, 16) else cross[lane]
            low = masked_bits(inputs[side], masks[lane][8:], 8)
            high = masked_bits(inputs[side], masks[lane][:8], 4)
            outputs[lane // 8] ^= lookup[low ^ (high << 8) ^ xors[lane]]
        state = struct.pack('<2Q', *outputs)
    final = bytearray(BLOCK_SIZE)
    for lane in range(BLOCK_SIZE):
        side = lane // 8
        value = masked_bits(state[side * 8:side * 8 + 8][::-1], final_masks[lane], 8)
        final[lane] = final_tables[lane][value ^ final_xors[lane]]
    return bytes(final)


#######################################################
def decrypt_resource_body(body, config, context_data, key_data, iv, chunk_size=0x80000):
    if len(key_data) != KEY_SIZE or len(iv) != BLOCK_SIZE:
        raise ValueError('The RDR2 cipher key or initial value has an invalid size.')
    context = read_tfit_context(context_data)
    key_words = struct.unpack('<36Q', key_data)
    output = bytearray(body)
    previous = bytes(iv)
    for start, end in encrypted_ranges(config, len(output), chunk_size):
        for position in range(start, end - BLOCK_SIZE + 1, BLOCK_SIZE):
            encrypted = bytes(output[position:position + BLOCK_SIZE])
            decoded = decrypt_tfit_block(encrypted, key_words, context)
            output[position:position + BLOCK_SIZE] = bytes(a ^ b for a, b in zip(decoded, previous))
            previous = encrypted
    return bytes(output)


#######################################################
def encrypted_ranges(config, data_size, chunk_size):
    if not isinstance(config, int) or not 0 <= config <= 255:
        raise ValueError('The resource encryption setting is invalid.')
    if not isinstance(data_size, int) or data_size < 0:
        raise ValueError('The resource data size is invalid.')
    if not isinstance(chunk_size, int) or chunk_size <= 0:
        raise ValueError('The resource read size is invalid.')

    head_setting = config & 3
    block_setting = (config >> 2) & 7
    stride_setting = config >> 5
    head_size = (1024 << (head_setting * 2)) if head_setting else 0
    block_size = (1024 << block_setting) if block_setting else 0
    block_stride = (stride_setting + 1) * 65536 if block_setting else 0
    tail_start = data_size - 1024
    ranges = []
    end_of_previous = 0

    def add_range(start, end):
        nonlocal end_of_previous
        start = max(start, end_of_previous, 0)
        end = min(end, data_size)
        if start < end:
            ranges.append((start, end))
            end_of_previous = end

    add_range(0, head_size)
    if head_size < tail_start:
        if block_size:
            if block_stride == chunk_size and tail_start < block_stride < data_size:
                end_of_previous = block_stride
            else:
                position = block_stride if end_of_previous else 0
                while position + block_size <= tail_start:
                    add_range(position, position + block_size)
                    position += block_stride
        add_range(tail_start, data_size)
    return ranges
