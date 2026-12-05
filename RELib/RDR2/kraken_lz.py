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
# Expand decoded Kraken commands using the current output as match history.
#######################################################
def expand_commands(history, output_size, literals, commands, distances, lengths,
                    literal_mode=1, window_start=0):
    output = bytearray(history)
    expand_commands_inplace(output, output_size, literals, commands, distances, lengths,
                            literal_mode, window_start)
    return bytes(output[len(history):])


#######################################################
def expand_commands_inplace(output, output_size, literals, commands, distances, lengths,
                            literal_mode=1, window_start=0):
    if not isinstance(output, bytearray):
        raise TypeError('The Kraken output must be a bytearray.')
    original_size = len(output)
    try:
        run_expansion(output, output_size, literals, commands, distances, lengths,
                      literal_mode, window_start)
    except Exception:
        del output[original_size:]
        raise


#######################################################
def run_expansion(output, output_size, literals, commands, distances, lengths,
                  literal_mode, window_start):
    if output_size < 0 or window_start < 0 or window_start > len(output):
        raise ValueError('The Kraken output range is invalid.')
    if literal_mode not in (0, 1):
        raise ValueError('This Kraken literal mode is not supported.')
    output_end = len(output) + output_size
    literal_index = 0
    distance_index = 0
    length_index = 0
    recent = [8, 8, 8]

    def read_length():
        nonlocal length_index
        if length_index >= len(lengths):
            raise ValueError('The Kraken length stream is incomplete.')
        length = lengths[length_index]
        length_index += 1
        if not isinstance(length, int) or length < 3:
            raise ValueError('The Kraken length value is invalid.')
        return length

    def append_literals(count):
        nonlocal literal_index
        if count < 0 or count > output_end - len(output):
            raise ValueError('Kraken literals exceed the output size.')
        if count > len(literals) - literal_index:
            raise ValueError('The Kraken literal stream is incomplete.')
        if literal_mode == 1:
            output.extend(literals[literal_index:literal_index + count])
            literal_index += count
            return
        for unused in range(count):
            source = len(output) - recent[0]
            if source < window_start:
                raise ValueError('A Kraken literal references unavailable history.')
            output.append((literals[literal_index] + output[source]) & 0xFF)
            literal_index += 1

    for command in commands:
        literal_count = command & 3
        if literal_count == 3:
            literal_count = read_length()
        append_literals(literal_count)
        offset_index = command >> 6
        if offset_index == 3:
            if distance_index >= len(distances):
                raise ValueError('The Kraken distance stream is incomplete.')
            distance = distances[distance_index]
            distance_index += 1
        else:
            distance = recent.pop(offset_index)
        if not isinstance(distance, int) or distance <= 0:
            raise ValueError('The Kraken match distance is invalid.')
        recent.insert(0, distance)
        del recent[3:]
        if distance > len(output) - window_start:
            raise ValueError('A Kraken match references unavailable history.')
        match_count = (command >> 2) & 15
        if match_count == 15:
            match_count = read_length() + 14
        else:
            match_count += 2
        if match_count > output_end - len(output):
            raise ValueError('A Kraken match exceeds the output size.')
        for unused in range(match_count):
            output.append(output[len(output) - distance])

    if distance_index != len(distances) or length_index != len(lengths):
        raise ValueError('A Kraken command stream has unused distance or length values.')
    append_literals(output_end - len(output))
    if literal_index != len(literals):
        raise ValueError('A Kraken command stream has unused literal data.')


#######################################################
# Read packed distances and length values.
#######################################################
def unpack_distances(data, packed_distances, packed_lengths, scale=0, extra=None):
    if not data:
        raise ValueError('The Kraken distance bits are incomplete.')
    if scale < 0 or scale > 128:
        raise ValueError('The Kraken distance scale is invalid.')
    if scale > 1 and (extra is None or len(extra) != len(packed_distances)):
        raise ValueError('The Kraken scaled distance stream is incomplete.')
    forward = 0
    backward = 0

    def read_bits(count, reverse):
        nonlocal forward, backward
        bit_index = backward if reverse else forward
        if bit_index + count > len(data) * 8:
            raise ValueError('The Kraken distance bits are incomplete.')
        value = 0
        for index in range(count):
            position = bit_index + index
            byte_index = len(data) - 1 - position // 8 if reverse else position // 8
            bit = (data[byte_index] >> (7 - position % 8)) & 1
            value = (value << 1) | bit
        if reverse:
            backward += count
        else:
            forward += count
        return value

    zero_bits = 0
    while read_bits(1, True) == 0:
        zero_bits += 1
        if zero_bits > 24:
            raise ValueError('The Kraken length count is too large.')
    long_count = (1 << zero_bits) + read_bits(zero_bits, True) - 1
    if long_count != sum(value == 255 for value in packed_lengths):
        raise ValueError('The Kraken length count does not match its stream.')

    distances = []
    for index, code in enumerate(packed_distances):
        reverse = bool(index % 2)
        if scale:
            count = code >> 3
            if count > 26:
                raise ValueError('The Kraken scaled distance is invalid.')
            distance = (((8 + (code & 7)) << count) | read_bits(count, reverse)) - 8
            if scale > 1:
                distance = distance * scale + extra[index]
        elif code < 240:
            count = (code >> 4) + 4
            bits = (1 << count) | read_bits(count, reverse)
            distance = (bits << 4) + (code & 15) - 248
        else:
            count = code - 240 + 4
            bits = (1 << count) | read_bits(count, reverse)
            distance = 8322816 + (bits << 12) + read_bits(12, reverse)
        if distance > 0x7FFFFFFF:
            raise ValueError('The Kraken match distance is too large.')
        distances.append(distance)

    long_lengths = []
    for index in range(long_count):
        reverse = bool(index % 2)
        zero_bits = 0
        while read_bits(1, reverse) == 0:
            zero_bits += 1
            if zero_bits > 24:
                raise ValueError('The Kraken length is too large.')
        value = ((1 << zero_bits) - 1) * 64 + read_bits(zero_bits + 6, reverse)
        long_lengths.append(value)

    if (forward + 7) // 8 + (backward + 7) // 8 != len(data):
        raise ValueError('The Kraken distance bits do not fit their streams.')
    lengths = []
    long_index = 0
    for value in packed_lengths:
        if value == 255:
            value += long_lengths[long_index]
            long_index += 1
        lengths.append(value + 3)
    return distances, lengths
