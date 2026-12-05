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

import os
import struct

from .resource import SYSTEM_BASE, read_pointer


MAX_DRAWABLES = 4096
MAX_CLOTHS = 64


#######################################################
# Read a value from a resource page.
#######################################################
def read_value(resource, pointer, pattern):
    size = struct.calcsize(pattern)
    return struct.unpack(pattern, read_pointer(resource, pointer, size))[0]


#######################################################
def system_pointer(resource, pointer, size=1):
    if not SYSTEM_BASE <= pointer < 0x60000000:
        return False
    offset = pointer - SYSTEM_BASE
    return offset <= len(resource['system_data']) and size <= len(resource['system_data']) - offset


#######################################################
def read_text(resource, pointer, maximum=256):
    if not system_pointer(resource, pointer):
        raise ValueError('The fragment group name is outside the resource.')
    data = resource['system_data']
    offset = pointer - SYSTEM_BASE
    end = data.find(b'\0', offset, min(len(data), offset + maximum))
    if end < 0:
        raise ValueError('The fragment group name is not terminated.')
    return data[offset:end].decode('utf-8', errors='replace')


#######################################################
def drawable_reader(reader):
    if reader is not None:
        return reader
    from .drawable import read_drawable
    return read_drawable


#######################################################
def source_name(resource):
    filename = os.path.basename(str(resource.get('source_path', '')).replace('\\', '/'))
    return os.path.splitext(filename)[0] or 'RDR2_Drawable'


#######################################################
# Read each drawable and its hash from a drawable dictionary.
#######################################################
def read_ydd(resource, reader=None):
    read_drawable = drawable_reader(reader)
    root = SYSTEM_BASE
    hashes = read_value(resource, root + 0x20, '<Q')
    pointers = read_value(resource, root + 0x30, '<Q')
    count = read_value(resource, root + 0x38, '<H')
    if count > MAX_DRAWABLES:
        raise ValueError('The drawable dictionary has too many entries.')
    if count and not system_pointer(resource, pointers, count * 8):
        raise ValueError('The drawable dictionary has an invalid entry list.')
    if hashes and not system_pointer(resource, hashes, count * 4):
        raise ValueError('The drawable dictionary has an invalid hash list.')
    drawables = []
    warnings = []
    for index in range(count):
        value = read_value(resource, hashes + index * 4, '<I') if hashes else None
        name = 'hash_{:08X}'.format(value) if value is not None else 'drawable_{}'.format(index)
        pointer = read_value(resource, pointers + index * 8, '<Q')
        try:
            if not system_pointer(resource, pointer):
                raise ValueError('The drawable pointer is invalid.')
            drawable = read_drawable(resource, pointer, name=name)
            drawable['hash'] = '{:08X}'.format(value) if value is not None else ''
            drawable['dictionary_index'] = index
            drawables.append(drawable)
        except (ValueError, struct.error) as error:
            warnings.append('Dictionary entry {} ({}): {}'.format(index, name, error))
    if not drawables:
        raise ValueError('The drawable dictionary has no readable models. ' + '; '.join(warnings))
    return drawables, warnings


#######################################################
# Find a fragment group's bone using the group's name and parent groups.
#######################################################
def read_group_bone(resource, groups, group_count, index, bones):
    tags = {str(bone.get('name', '')): bone.get('tag') for bone in bones}
    visited = set()
    group_name = ''
    while index != 0xFF and index < group_count and index not in visited:
        visited.add(index)
        group = read_value(resource, groups + index * 8, '<Q')
        if not system_pointer(resource, group, 0x50):
            raise ValueError('A fragment group pointer is invalid.')
        name = read_text(resource, group + 0x4F)
        if not group_name:
            group_name = name
        if name in tags:
            return group_name, name, tags[name]
        index = read_value(resource, group + 6, '<B')
    return group_name, '', None


#######################################################
def apply_fragment_shaders(drawable, body):
    if not drawable.get('shaders'):
        drawable['shaders'] = body.get('shaders', [])


#######################################################
def read_cloth_parts(resource, read_drawable, body, name, seen, warnings):
    result = []
    root = SYSTEM_BASE
    entries = read_value(resource, root + 0x48, '<Q')
    count = read_value(resource, root + 0x50, '<H')
    if count > MAX_CLOTHS:
        raise ValueError('The fragment has too many cloth parts.')
    if count and not system_pointer(resource, entries, count * 16):
        raise ValueError('The fragment cloth list is invalid.')
    for index in range(count):
        try:
            cloth = read_value(resource, entries + index * 16, '<Q')
            if not cloth:
                continue
            if not system_pointer(resource, cloth, 0x20):
                raise ValueError('The cloth pointer is invalid.')
            pointer = read_value(resource, cloth + 0x18, '<Q')
            if not pointer or pointer in seen:
                continue
            if not system_pointer(resource, pointer):
                raise ValueError('The cloth drawable pointer is invalid.')
            seen.add(pointer)
            drawable = read_drawable(resource, pointer, name='{}_cloth_{}'.format(name, index), allow_empty=True)
            if drawable.get('geometries'):
                apply_fragment_shaders(drawable, body)
                drawable['fragment_part'] = 'cloth'
                drawable['fragment_index'] = index
                result.append(drawable)
        except (ValueError, struct.error) as error:
            warnings.append('Cloth part {}: {}'.format(index, error))
    return result


#######################################################
def read_physics_parts(resource, read_drawable, body, name, seen, warnings):
    root = SYSTEM_BASE
    group = read_value(resource, root + 0x90, '<Q')
    if not group:
        return []
    if not system_pointer(resource, group, 0x28):
        raise ValueError('The fragment physics group is invalid.')
    lod = 0
    for index in range(3):
        candidate = read_value(resource, group + 0x10 + index * 8, '<Q')
        if candidate:
            if not system_pointer(resource, candidate, 0x147):
                raise ValueError('The fragment physics detail level is invalid.')
            lod = candidate
            break
    if not lod:
        return []
    groups = read_value(resource, lod + 0xC8, '<Q')
    group_indices = read_value(resource, lod + 0x110, '<Q')
    pointers = read_value(resource, lod + 0x118, '<Q')
    group_count = read_value(resource, lod + 0x140, '<B')
    count = read_value(resource, lod + 0x146, '<B')
    if count and (not system_pointer(resource, pointers, count * 8) or
                  not system_pointer(resource, group_indices, count * 2)):
        raise ValueError('The fragment physics parts list is invalid.')
    if group_count and not system_pointer(resource, groups, group_count * 8):
        raise ValueError('The fragment group list is invalid.')
    result = []
    for index in range(count):
        try:
            pointer = read_value(resource, pointers + index * 8, '<Q')
            if not pointer or pointer in seen:
                continue
            if not system_pointer(resource, pointer):
                raise ValueError('The physics drawable pointer is invalid.')
            seen.add(pointer)
            drawable = read_drawable(resource, pointer, name='{}_part_{}'.format(name, index), allow_empty=True)
            if not drawable.get('geometries'):
                continue
            apply_fragment_shaders(drawable, body)
            drawable['fragment_part'] = 'physics'
            drawable['fragment_index'] = index
            group_index = read_value(resource, group_indices + index * 2, '<H')
            if group_index < group_count:
                try:
                    group_name, bone_name, bone_tag = read_group_bone(
                        resource, groups, group_count, group_index, body.get('bones', []))
                    drawable['fragment_group_name'] = group_name
                    if bone_name:
                        drawable['fragment_bone_name'] = bone_name
                    if bone_tag is not None:
                        drawable['fragment_bone_tag'] = int(bone_tag)
                except (ValueError, struct.error) as error:
                    warnings.append('Physics part {} group: {}'.format(index, error))
            result.append(drawable)
        except (ValueError, struct.error) as error:
            warnings.append('Physics part {}: {}'.format(index, error))
    return result


#######################################################
# Read the main drawable, cloth and physics parts of a fragment.
#######################################################
def read_yft(resource, reader=None):
    read_drawable = drawable_reader(reader)
    root = SYSTEM_BASE
    pointer = read_value(resource, root + 0x20, '<Q')
    if not system_pointer(resource, pointer):
        raise ValueError('The fragment has no readable main drawable.')
    name = source_name(resource)
    body = read_drawable(resource, pointer, name=name, allow_empty=True)
    body['fragment_part'] = 'main'
    seen = {pointer}
    warnings = []
    drawables = [body] if body.get('geometries') else []
    for label, reader_function in (('Cloth', read_cloth_parts), ('Physics', read_physics_parts)):
        try:
            drawables.extend(reader_function(resource, read_drawable, body, name, seen, warnings))
        except (ValueError, struct.error) as error:
            warnings.append('{} parts: {}'.format(label, error))
    if not drawables:
        raise ValueError('The fragment has no readable model geometry. ' + '; '.join(warnings))
    if any(part['fragment_part'] != 'main' for part in drawables):
        warnings.append('Fragment parts are imported separately; their attachment and physics are not reconstructed.')
    return drawables, warnings
