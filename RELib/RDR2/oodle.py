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

import io


BLOCK_SIZE = 256 * 1024
KRAKEN_SUBCHUNK_SIZE = 128 * 1024
READ_SIZE = 1024 * 1024
MAX_OUTPUT_SIZE = 1024 * 1024 * 1024
DECODERS = {5, 6, 10, 11, 12}
LARGE_BLOCK_DECODERS = {6, 10, 12}


#######################################################
def read_exact(stream, size, message):
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            raise ValueError(message)
        data.extend(chunk)
    return data


#######################################################
# Check the 128 KiB chunks inside one Kraken quantum.
#######################################################
def parse_kraken_quantum(data, expected_size):
    if not 0 < expected_size <= BLOCK_SIZE:
        raise ValueError('The Kraken quantum output size is invalid.')
    view = memoryview(data)
    position = 0
    decoded = 0
    chunks = []
    while decoded < expected_size:
        if len(view) - position < 3:
            raise ValueError('The Kraken chunk header is incomplete.')
        header = int.from_bytes(view[position:position + 3], 'big')
        flags = header & 0xFC0000
        if flags not in (0x800000, 0x880000):
            raise ValueError('The Kraken chunk mode is not supported.')
        size = header & 0x3FFFF
        decoded_size = min(KRAKEN_SUBCHUNK_SIZE, expected_size - decoded)
        position += 3
        if size == 0 or size > decoded_size or size > len(view) - position:
            raise ValueError('The Kraken chunk size is invalid.')
        if size == decoded_size and flags != 0x800000:
            raise ValueError('The Kraken raw chunk has invalid flags.')
        chunks.append({'offset': position, 'size': size, 'decoded_size': decoded_size,
                       'raw': size == decoded_size, 'mode': (flags >> 19) & 1})
        position += size
        decoded += decoded_size
    if position != len(view):
        raise ValueError('The Kraken quantum has unexpected trailing data.')
    return chunks


#######################################################
# Decode the supported Kraken chunk streams.
#######################################################
def decode_kraken_quantum(data, expected_size, history, window_start):
    from .kraken_entropy import decode_array
    from .kraken_lz import expand_commands_inplace, unpack_distances

    chunks = parse_kraken_quantum(data, expected_size)
    if not isinstance(history, bytearray):
        raise ValueError('The Kraken output buffer is not editable.')
    start = len(history)
    try:
        for chunk in chunks:
            payload = data[chunk['offset']:chunk['offset'] + chunk['size']]
            if chunk['raw']:
                history.extend(payload)
                continue
            position = 0
            seed = b''
            if len(history) == window_start:
                if chunk['decoded_size'] < 8 or len(payload) < 8:
                    raise ValueError('The Kraken chunk has no initial history.')
                seed = bytes(payload[:8])
                position = 8
            if position >= len(payload) or payload[position] & 0x80:
                raise ValueError('This Kraken chunk stream is not supported yet.')
            literals, position = decode_array(payload, position, chunk['decoded_size'])
            commands, position = decode_array(payload, position, chunk['decoded_size'])
            if position >= len(payload):
                raise ValueError('The Kraken distance stream is incomplete.')
            scale = 0
            if payload[position] & 0x80:
                scale = payload[position] - 127
                position += 1
            packed_distances, position = decode_array(payload, position, len(commands))
            extra = None
            if scale > 1:
                extra, position = decode_array(payload, position, len(packed_distances))
                if len(extra) != len(packed_distances):
                    raise ValueError('The Kraken scaled distance stream has an invalid size.')
            packed_lengths, position = decode_array(payload, position, chunk['decoded_size'] // 4)
            distances, lengths = unpack_distances(payload[position:], packed_distances, packed_lengths,
                                                   scale=scale, extra=extra)
            history.extend(seed)
            expand_commands_inplace(history, chunk['decoded_size'] - len(seed), literals,
                                    commands, distances, lengths, literal_mode=chunk['mode'],
                                    window_start=window_start)
    except Exception:
        del history[start:]
        raise


#######################################################
# Read Kraken blocks and the supported Oodle short forms.
#######################################################
def read_stored_blocks(stream, expected_size, independent_kraken=False):
    if not isinstance(expected_size, int) or expected_size < 0 or expected_size > MAX_OUTPUT_SIZE:
        raise ValueError('The Oodle output size is invalid.')
    output = bytearray()
    window_start = 0
    while len(output) < expected_size:
        header = read_exact(stream, 2, 'The Oodle block header is incomplete.')
        if header[0] & 0x3F != 0x0C or header[1] & 0x7F not in DECODERS:
            raise ValueError('The Oodle block header is invalid.')
        if header[1] & 0x80:
            raise ValueError('Oodle blocks with checksums are not supported yet.')
        if independent_kraken and header[0] & 0x80 and header[1] & 0x7F == 6:
            window_start = len(output)
        remaining = min(BLOCK_SIZE, expected_size - len(output))
        if not header[0] & 0x40:
            decoder = header[1] & 0x7F
            if decoder not in LARGE_BLOCK_DECODERS:
                raise ValueError('Compressed Oodle blocks for decoder {} are not supported yet.'.format(decoder))
            quantum = read_exact(stream, 3, 'The Oodle quantum header is incomplete.')
            marker = int.from_bytes(quantum, 'big')
            if marker == 0x07FFFF:
                fill = read_exact(stream, 1, 'The Oodle repeated-byte block is incomplete.')
                output.extend(fill * remaining)
                continue
            if marker & ~0x3FFFF or marker == 0x3FFFF:
                raise ValueError('This Oodle quantum mode is not supported yet.')
            stored_size = (marker & 0x3FFFF) + 1
            if stored_size > remaining:
                raise ValueError('The Oodle quantum exceeds its output block.')
            if stored_size != remaining:
                if decoder != 6:
                    raise ValueError('Compressed Oodle blocks for decoder {} are not supported yet.'.format(decoder))
                quantum_data = read_exact(stream, stored_size, 'The Kraken quantum is incomplete.')
                decode_kraken_quantum(quantum_data, remaining, output, window_start)
                continue
        while remaining:
            part = stream.read(min(READ_SIZE, remaining))
            if not part:
                raise ValueError('The stored Oodle block is incomplete.')
            output.extend(part)
            remaining -= len(part)
    while True:
        tail = stream.read(READ_SIZE)
        if not tail:
            break
        if any(tail):
            raise ValueError('The Oodle stream has unexpected trailing data.')
    return output


#######################################################
def read_stored_bytes(data, expected_size, independent_kraken=False):
    return bytes(read_stored_blocks(io.BytesIO(data), expected_size, independent_kraken))
