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


BONE_SIZE = 0xE0
SKELETON_VTABLE = 0x006B2778
EMPTY_FLOAT = 0x7F800001
MATRIX_LAST_FLOAT = 0x7FC00001


#######################################################
# Write vectors with the padding value used by IV bones.
#######################################################
def write_vector(page, pointer, values):
    values = tuple(float(value) for value in values)
    if len(values) != 3 or not all(math.isfinite(value) for value in values):
        raise ValueError('A bone contains an invalid vector.')
    page.write(pointer, struct.pack('<3fI', *(values + (EMPTY_FLOAT,))))


#######################################################
def rotation_rows(quaternion):
    x, y, z, w = (float(value) for value in quaternion)
    length = math.sqrt(x*x + y*y + z*z + w*w)
    if not math.isfinite(length) or length < 1e-12:
        raise ValueError('A bone has an invalid rotation.')
    x, y, z, w = (value / length for value in (x, y, z, w))
    return (
        (1 - 2*(y*y + z*z), 2*(x*y + z*w), 2*(x*z - y*w)),
        (2*(x*y - z*w), 1 - 2*(x*x + z*z), 2*(y*z + x*w)),
        (2*(x*z + y*w), 2*(y*z - x*w), 1 - 2*(x*x + y*y)),
    )


#######################################################
def write_matrix(page, pointer, rows, translation, last_word):
    for index, row in enumerate(rows):
        write_vector(page, pointer + index * 16, row)
    values = tuple(float(value) for value in translation)
    if len(values) != 3 or not all(math.isfinite(value) for value in values):
        raise ValueError('A bone matrix has an invalid translation.')
    page.write(pointer + 48, struct.pack('<3fI', *(values + (last_word,))))


#######################################################
def bone_field(bone, name, default):
    value = bone.get('fields', {}).get(name)
    if value is None:
        return default
    try:
        return tuple(float(item) for item in value.split()) if isinstance(value, str) else tuple(value)
    except (TypeError, ValueError) as error:
        raise ValueError('Bone {} has invalid {} data.'.format(bone['name'], name)) from error


#######################################################
# Write bone links, indices and current rest transforms.
#######################################################
def write_skeleton(system, skeleton):
    bones = sorted(skeleton['bones'], key=lambda bone: bone['index'])
    count = len(bones)
    if not 1 <= count <= 255 or [bone['index'] for bone in bones] != list(range(count)):
        raise ValueError('The skeleton bone numbers are not consecutive.')
    parents = [bone.get('parent_index') for bone in bones]
    if sum(parent is None for parent in parents) != 1 or parents[0] is not None:
        raise ValueError('The IV skeleton needs one root bone.')
    if any(parent is not None and (not isinstance(parent, int) or parent < 0 or parent >= index)
           for index, parent in enumerate(parents)):
        raise ValueError('Every parent must precede its child in the IV skeleton.')
    ids = [int(bone['id']) for bone in bones]
    if len(set(ids)) != count or any(value < 0 or value > 0xFFFF for value in ids):
        raise ValueError('The skeleton bone IDs are invalid.')
    signature = skeleton.get('signature')
    hierarchy_value = skeleton.get('hierarchy_value')
    flags = int(skeleton.get('flags_raw', 0))
    locks = tuple(int(value) for value in skeleton.get('lock_counts', (0, 0, 0)))
    if not isinstance(signature, int) or not 0 <= signature <= 0xFFFFFFFF:
        raise ValueError('The source skeleton signature is missing.')
    if not isinstance(hierarchy_value, int) or not 0 <= hierarchy_value <= 0xFFFFFFFF:
        raise ValueError('The source skeleton hierarchy value is missing.')
    if not 0 <= flags <= 15 or len(locks) != 3 or any(not 0 <= value <= 0xFFFF for value in locks):
        raise ValueError('The skeleton flags or counts are invalid.')

    header = system.allocate(0x40)
    array = system.allocate(count * BONE_SIZE)
    parents_table = system.allocate(count * 4)
    matrices = system.allocate(count * 64)
    world_matrices = system.allocate(count * 64) if flags & 4 else 0
    inverse_matrices = system.allocate(count * 64) if flags & 4 else 0
    system.pack(header, '<II', array, parents_table)
    system.pack(header + 8, '<III', world_matrices, inverse_matrices, matrices)
    system.pack(header + 0x14, '<4H', count, *locks)
    system.pack(header + 0x1C, '<I', flags)
    if flags & 2:
        mapping = system.allocate(count * 4)
        system.pack(header + 0x20, '<IHH', mapping, count, count)
        for index, (bone_id, bone_index) in enumerate(sorted((bone['id'], bone['index']) for bone in bones)):
            system.pack(mapping + index * 4, '<HH', bone_id, bone_index)
    system.pack(header + 0x28, '<III', hierarchy_value, signature, 0)
    system.pack(header + 0x34, '<I', SKELETON_VTABLE)

    children = {index: [] for index in range(count)}
    for index, parent in enumerate(parents):
        if parent is not None:
            children[parent].append(index)
    for index, bone in enumerate(bones):
        pointer = array + index * BONE_SIZE
        name = bone['name']
        try:
            encoded = name.encode('utf-8')
        except (AttributeError, UnicodeError) as error:
            raise ValueError('A bone has an invalid name.') from error
        if not encoded or b'\0' in encoded or any(byte < 32 for byte in encoded):
            raise ValueError('A bone has an invalid name.')
        name_pointer = system.allocate(len(encoded) + 1, 1)
        system.write(name_pointer, encoded + b'\0')
        system.pack(pointer, '<II', name_pointer, int(bone['flags_raw']))
        parent = parents[index]
        siblings = children[parent] if parent is not None else []
        next_bone = 0
        if parent is not None:
            sibling_position = siblings.index(index)
            if sibling_position + 1 < len(siblings):
                next_bone = array + siblings[sibling_position + 1] * BONE_SIZE
        child = array + children[index][0] * BONE_SIZE if children[index] else 0
        parent_pointer = array + parent * BONE_SIZE if parent is not None else 0
        system.pack(pointer + 8, '<III', next_bone, child, parent_pointer)
        mirror = int(bone['mirror'])
        counts = tuple(int(value) for value in bone['flag_counts'])
        if not 0 <= mirror < count or len(counts) != 3 or any(not 0 <= value <= 255 for value in counts):
            raise ValueError('Bone {} has invalid mirror or flag counts.'.format(name))
        system.pack(pointer + 0x14, '<HHH3B', index, ids[index], mirror, *counts)
        system.pack(parents_table + index * 4, '<I', 0 if parent is None else parent)
        write_vector(system, pointer + 0x20, bone['offset'])
        write_vector(system, pointer + 0x30, bone['euler'])
        q = tuple(float(value) for value in bone['quaternion'])
        if len(q) != 4 or not all(math.isfinite(value) for value in q):
            raise ValueError('A bone has an invalid quaternion.')
        system.pack(pointer + 0x40, '<4f', *q)
        write_vector(system, pointer + 0x50, (0, 0, 0))
        write_vector(system, pointer + 0x60, bone['world_offset'])
        defaults = {'orient': bone['euler'], 'sorient': (0, 0, 0), 'transmin': (0, 0, 0),
                    'transmax': (0, 0, 0), 'rotmin': (-math.pi,)*3, 'rotmax': (math.pi,)*3}
        for offset, field in ((0x70, 'orient'), (0x80, 'sorient'), (0x90, 'transmin'),
                              (0xA0, 'transmax'), (0xB0, 'rotmin'), (0xC0, 'rotmax')):
            write_vector(system, pointer + offset, bone_field(bone, field, defaults[field]))
        write_matrix(system, matrices + index * 64, rotation_rows(q), bone['offset'], MATRIX_LAST_FLOAT)
        if world_matrices:
            world = rotation_rows(bone['world_quaternion'])
            inverse = tuple(tuple(world[column][row] for column in range(3)) for row in range(3))
            write_matrix(system, world_matrices + index * 64, world, (0, 0, 0), EMPTY_FLOAT)
            write_matrix(system, inverse_matrices + index * 64, inverse, (0, 0, 0), EMPTY_FLOAT)
    return header
