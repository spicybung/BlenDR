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

from .resource import read_pointer
from .texture import read_dictionary


MAX_BONES = 4096
MAX_SHADERS = 4096
MAX_PARAMETERS = 4096


#######################################################
# Read values from either resource page.
#######################################################
def read_value(resource, pointer, pattern):
    return struct.unpack(pattern, read_pointer(resource, pointer, struct.calcsize(pattern)))[0]


#######################################################
def read_string(resource, pointer):
    if not pointer:
        return ''
    section = pointer & 0xF0000000
    if section == 0x50000000:
        data = resource['system_data']
    elif section == 0x60000000:
        data = resource['graphics_data']
    else:
        raise ValueError('A drawable name points outside its resource.')
    if pointer >> 32:
        raise ValueError('A drawable name points outside its resource.')
    offset = pointer & 0x0FFFFFFF
    if offset >= len(data):
        raise ValueError('A drawable name points outside its resource.')
    end = data.find(b'\0', offset, min(len(data), offset + 1024))
    if end < 0:
        raise ValueError('A drawable name is not terminated.')
    try:
        return data[offset:end].decode('utf-8')
    except UnicodeDecodeError as error:
        raise ValueError('A drawable name is not valid UTF-8.') from error


#######################################################
# Read the bone transforms, names and parent links.
#######################################################
def read_skeleton(resource, pointer):
    if not pointer:
        return []
    read_pointer(resource, pointer, 0x60)
    bone_pointer = read_value(resource, pointer + 0x28, '<Q')
    bone_count = read_value(resource, pointer + 0x5E, '<H')
    if bone_count > MAX_BONES:
        raise ValueError('The RDR2 skeleton has too many bones.')
    if not bone_count:
        return []
    if not bone_pointer:
        raise ValueError('The RDR2 skeleton has no bone data.')
    read_pointer(resource, bone_pointer, bone_count * 0x50)
    bones = []
    for index in range(bone_count):
        data = read_pointer(resource, bone_pointer + index * 0x50, 0x50)
        rotation = struct.unpack_from('<4f', data, 0)
        position = struct.unpack_from('<3f', data, 0x10)
        scale = struct.unpack_from('<3f', data, 0x20)
        name_pointer = struct.unpack_from('<Q', data, 0x30)[0]
        parent = struct.unpack_from('<h', data, 0x46)[0]
        bone_index, tag = struct.unpack_from('<HH', data, 0x48)
        name = read_string(resource, name_pointer)
        if not name:
            raise ValueError('An RDR2 skeleton bone has no name.')
        if not all(math.isfinite(value) for value in rotation + position + scale):
            raise ValueError('An RDR2 skeleton bone has a non-finite transform.')
        if sum(value * value for value in rotation) < 1e-20:
            raise ValueError('An RDR2 skeleton bone has a zero rotation.')
        if parent < -1 or parent >= bone_count or parent == index:
            raise ValueError('An RDR2 skeleton bone has an invalid parent.')
        bones.append({'name': name, 'tag': tag, 'index': bone_index,
                      'parent_index': parent, 'position': position, 'rotation': rotation,
                      'scale': scale, 'flags': ''})
    for index, bone in enumerate(bones):
        seen = {index}
        parent = bone['parent_index']
        while parent != -1:
            if parent in seen:
                raise ValueError('The RDR2 skeleton contains a parent cycle.')
            seen.add(parent)
            parent = bones[parent]['parent_index']
    return bones


#######################################################
# Match known texture parameter hashes to their names.
#######################################################
def name_hash(name):
    value = 0
    for byte in name.lower().encode('ascii'):
        value = (value + byte) & 0xFFFFFFFF
        value = (value + (value << 10)) & 0xFFFFFFFF
        value ^= value >> 6
    value = (value + (value << 3)) & 0xFFFFFFFF
    value ^= value >> 11
    return (value + (value << 15)) & 0xFFFFFFFF


TEXTURE_NAMES = (
    'diffusetex', 'diffusetexture_layer0', 'lyr0diffusetex', 'diffusetexture', 'diffusetex2',
    'bumptex', 'bumptexture_layer0', 'lyr0normaltex', 'bumptexture',
    'speculartex', 'materialmapatexture_layer0', 'lyr0materialatex', 'speculartexture',
)
TEXTURE_HASHES = {name_hash(name): name for name in TEXTURE_NAMES}


#######################################################
def named_child(name, value):
    return {'name': name, 'value': str(value)}


#######################################################
def read_texture_name(resource, textures, texture_count, index):
    if index >= texture_count:
        raise ValueError('An RDR2 shader texture index is out of range.')
    if not textures:
        raise ValueError('The RDR2 shader texture list is missing.')
    texture = read_value(resource, textures + index * 8, '<Q')
    if not texture:
        return ''
    name = read_value(resource, texture + 0x28, '<Q')
    return read_string(resource, name)


#######################################################
def read_constants(resource, buffers, buffer_count, info):
    index = (info >> 2) & 0x3F
    offset = (info >> 8) & 0xFFF
    length = (info >> 20) & 0xFFF
    if index >= buffer_count or not buffers:
        raise ValueError('An RDR2 shader constant buffer index is out of range.')
    if not length:
        return []
    if length > 4096 or length % 4:
        raise ValueError('An RDR2 shader constant has an unsupported size.')
    # Each constant buffer has four render-thread pointers.
    buffer = read_value(resource, buffers + index * 32, '<Q')
    if not buffer:
        raise ValueError('An RDR2 shader constant buffer is missing.')
    data = read_pointer(resource, buffer + offset, length)
    values = struct.unpack('<{}f'.format(length // 4), data)
    if not all(math.isfinite(value) for value in values):
        raise ValueError('An RDR2 shader constant is not finite.')
    return list(values)


#######################################################
def read_material(resource, pointer):
    read_pointer(resource, pointer, 0x40)
    shader_hash = read_value(resource, pointer, '<I')
    buffers = read_value(resource, pointer + 0x08, '<Q')
    textures = read_value(resource, pointer + 0x10, '<Q')
    parameters = read_value(resource, pointer + 0x20, '<Q')
    bucket = read_value(resource, pointer + 0x39, '<B') & 0x7F
    items = []
    if parameters:
        header = read_pointer(resource, parameters, 8)
        buffer_count, texture_count, _, _ = struct.unpack_from('<4B', header)
        count = struct.unpack_from('<I', header, 4)[0]
        if count > MAX_PARAMETERS:
            raise ValueError('An RDR2 shader has too many parameters.')
        data = read_pointer(resource, parameters + 8, count * 8)
        for index in range(count):
            parameter_hash, info = struct.unpack_from('<II', data, index * 8)
            kind = info & 3
            name = TEXTURE_HASHES.get(parameter_hash, 'hash_{:08X}'.format(parameter_hash))
            attributes = {'name': name, 'hash': '{:08X}'.format(parameter_hash), 'info': str(info)}
            if kind == 0:
                texture_index = (info >> 2) & 0xFF
                attributes['type'] = 'Texture'
                attributes['index'] = str(texture_index)
                attributes['texture'] = read_texture_name(resource, textures, texture_count, texture_index)
            elif kind == 3:
                attributes['type'] = 'CBuffer'
                values = read_constants(resource, buffers, buffer_count, info)
                attributes['values'] = ' '.join('{:.9g}'.format(value) for value in values)
            else:
                attributes['type'] = 'Sampler' if kind == 2 else 'UnorderedAccess'
            items.append({'name': 'Item', 'attributes': attributes})
    return {'name': 'Item', 'children': [
        named_child('Name', 'hash_{:08X}'.format(shader_hash)),
        {'name': 'DrawBucket', 'attributes': {'value': str(bucket)}},
        {'name': 'Parameters', 'children': [{'name': 'Items', 'children': items}]},
    ]}


#######################################################
def read_materials(resource, shader_group):
    if not shader_group:
        return []
    read_pointer(resource, shader_group, 0x20)
    array = read_value(resource, shader_group + 0x10, '<Q')
    count = read_value(resource, shader_group + 0x18, '<H')
    if count > MAX_SHADERS:
        raise ValueError('The drawable has too many shaders.')
    if count and not array:
        raise ValueError('The drawable shader list is missing.')
    if count:
        read_pointer(resource, array, count * 8)
    shaders = []
    for index in range(count):
        pointer = read_value(resource, array + index * 8, '<Q')
        if not pointer:
            raise ValueError('A drawable shader is missing.')
        shaders.append(read_material(resource, pointer))
    return shaders


#######################################################
# Read textures stored inside this drawable's shader group.
#######################################################
def read_embedded_textures(resource, shader_group):
    if not shader_group:
        return [], []
    dictionary = read_value(resource, shader_group + 0x08, '<Q')
    if not dictionary:
        return [], []
    texture_resource = dict(resource)
    texture_resource['version'] = 2
    return read_dictionary(texture_resource, root=dictionary)
