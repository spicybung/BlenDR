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

"""Build IV openFormats skeleton and weights from an authored Blender rig.

The layout follows the GTA IV GIMS-Evo skeleton and skinned mesh writers.
Transforms are rest transforms in armature space; pose transforms are not baked.
"""

import math


def bone_setting(bone, name, key):
    settings = getattr(bone, 'blendr_wdr_bone', None)
    if settings is not None and settings.is_property_set(name):
        value = int(getattr(settings, name))
        if value >= 0:
            return value
    value = bone.get(key)
    return None if value is None else int(value)


def vector_text(values):
    values = tuple(float(value) for value in values)
    if not all(math.isfinite(value) for value in values):
        raise ValueError('Skeleton has a non-finite transform')
    return ' '.join('{:.8f}'.format(value) for value in values)


def get_armature(obj):
    modifiers = [modifier for modifier in obj.modifiers
                 if modifier.type == 'ARMATURE' and modifier.show_viewport]
    if len(modifiers) > 1:
        raise ValueError('{} uses more than one armature modifier'.format(obj.name))
    modifier_rig = modifiers[0].object if modifiers else None
    parent_rig = obj.parent if obj.parent and obj.parent.type == 'ARMATURE' else None
    if modifier_rig is not None and modifier_rig.type != 'ARMATURE':
        raise ValueError('{} has an invalid armature modifier'.format(obj.name))
    if modifier_rig and parent_rig and modifier_rig != parent_rig:
        raise ValueError('{} has different parent and modifier armatures'.format(obj.name))
    return modifier_rig or parent_rig


def make_skeleton(armature):
    if armature is None or armature.type != 'ARMATURE':
        raise ValueError('A Blender armature is required for skin export')
    bones = list(armature.data.bones)
    roots = [bone for bone in bones if bone.parent is None]
    if len(roots) != 1:
        raise ValueError('The IV skin exporter needs exactly one root bone')
    ordered = []

    def visit(bone):
        ordered.append(bone)
        for child in bone.children:
            visit(child)

    visit(roots[0])
    if len(ordered) != len(bones) or len(ordered) > 256:
        raise ValueError('The skeleton must have 1 to 256 reachable bones')
    for bone in ordered:
        if not bone.name or any(character.isspace() or character in '{}\\/' for character in bone.name):
            raise ValueError('Bone names must not contain whitespace, braces or path separators')
    # Keep imported indices and assign unused ones to new bones.
    imported_indices = [bone_setting(bone, 'index', 'blendr_bone_index') for bone in ordered]
    if any(index is not None for index in imported_indices):
        used = [int(index) for index in imported_indices if index is not None]
        if len(set(used)) != len(used) or any(index < 0 or index >= len(ordered) for index in used):
            raise ValueError('Imported bone indices must be unique and within the new skeleton')
        free = iter(index for index in range(len(ordered)) if index not in used)
        index_by_name = {bone.name: int(index) if index is not None else next(free)
                         for bone, index in zip(ordered, imported_indices)}
    else:
        index_by_name = {bone.name: index for index, bone in enumerate(ordered)}
    ids = []
    ids_by_name = {}
    for bone in ordered:
        bone_id = bone_setting(bone, 'id', 'blendr_bone_id')
        if bone_id is None:
            continue
        if bone_id < 0 or bone_id > 65535 or bone_id in ids:
            raise ValueError('Bone IDs must be unique unsigned 16-bit values')
        ids.append(bone_id)
        ids_by_name[bone.name] = bone_id
    for bone in ordered:
        if bone.name in ids_by_name:
            continue
        bone_id = index_by_name[bone.name]
        while bone_id in ids:
            bone_id += 1
        if bone_id > 65535:
            raise ValueError('No unused 16-bit bone ID remains')
        ids.append(bone_id)
        ids_by_name[bone.name] = bone_id
    flags = armature.get('blendr_skeleton_flags', 'HaveBoneMappings HaveBoneWorldOrient AuthoredOrientation')
    if not isinstance(flags, str) or any(character in flags for character in '{}\r\n'):
        raise ValueError('The skeleton flags are invalid')
    lines = ['Version 107 11', 'NumBones {}'.format(len(ordered)), 'Flags ' + flags]

    def write_bone(bone, depth):
        indentation = '\t' * depth
        index = index_by_name[bone.name]
        local = bone.matrix_local.copy()
        if bone.parent is not None:
            local = bone.parent.matrix_local.inverted() @ local
        location, rotation, scale = local.decompose()
        if any(abs(float(value) - 1.0) > 1e-5 for value in scale):
            raise ValueError('Scaled rest bones are not supported: {}'.format(bone.name))
        if abs(local.determinant()) < 1e-10:
            raise ValueError('Singular rest transform on bone {}'.format(bone.name))
        euler = rotation.to_euler('XYZ')
        # The GIMS writer stores bone scale relative to its parent's scale.
        scale_delta = (0.0, 0.0, 0.0)
        mirror = bone_setting(bone, 'mirror', 'blendr_bone_mirror_index')
        if mirror is None:
            mirror = index
        if mirror < 0 or mirror >= len(ordered):
            raise ValueError('Bone {} has an invalid mirror index'.format(bone.name))
        flags = bone.get('blendr_bone_flags', '')
        if not isinstance(flags, str) or any(character in flags for character in '{}\r\n'):
            raise ValueError('Bone {} has invalid flags'.format(bone.name))
        lines.extend([
            indentation + 'bone ' + bone.name,
            indentation + '{',
            indentation + '\tFlags ' + flags,
            indentation + '\tIndex {}'.format(index),
            indentation + '\tId {}'.format(ids_by_name[bone.name]),
            indentation + '\tMirror {}'.format(mirror),
            indentation + '\tLocalOffset ' + vector_text(location),
            indentation + '\tRotationEuler ' + vector_text(euler),
            indentation + '\tRotationQuaternion ' + vector_text((rotation.x, rotation.y, rotation.z, rotation.w)),
            indentation + '\tScale ' + vector_text(scale_delta),
            indentation + '\tWorldOffset ' + vector_text(bone.matrix_local.translation),
            indentation + '\tOrient ' + vector_text(bone.get('blendr_bone_orient', euler)),
            indentation + '\tSorient ' + vector_text(bone.get('blendr_bone_sorient', (0.0, 0.0, 0.0))),
            indentation + '\tTransMin ' + vector_text(bone.get('blendr_bone_transmin', (0.0, 0.0, 0.0))),
            indentation + '\tTransMax ' + vector_text(bone.get('blendr_bone_transmax', (1.0, 1.0, 1.0))),
            indentation + '\tRotMin ' + vector_text(bone.get('blendr_bone_rotmin', (-math.pi, -math.pi, -math.pi))),
            indentation + '\tRotMax ' + vector_text(bone.get('blendr_bone_rotmax', (math.pi, math.pi, math.pi))),
        ])
        if bone.children:
            lines.extend([indentation + '\tChildren {}'.format(len(bone.children)), indentation + '\t{'])
            for child in bone.children:
                write_bone(child, depth + 2)
            lines.append(indentation + '\t}')
        lines.append(indentation + '}')

    write_bone(roots[0], 0)
    return {'text': '\n'.join(lines) + '\n', 'index_by_name': index_by_name,
            'id_by_name': ids_by_name,
            'bone_count': len(ordered)}


def vertex_influences(obj, vertex_index, index_by_name, allow_unweighted=False):
    if vertex_index < 0 or vertex_index >= len(obj.data.vertices):
        raise ValueError('The evaluated vertex has no matching skin vertex')
    influences = []
    for group_weight in obj.data.vertices[vertex_index].groups:
        weight = float(group_weight.weight)
        if not math.isfinite(weight) or weight < 0:
            raise ValueError('Invalid skin weight on vertex {}'.format(vertex_index))
        if weight == 0:
            continue
        name = obj.vertex_groups[group_weight.group].name
        if name not in index_by_name:
            raise ValueError('Vertex group {} has no matching bone'.format(name))
        influences.append((index_by_name[name], weight))
    if not influences and allow_unweighted:
        return (), ()
    if not influences or len(influences) > 4:
        raise ValueError('Vertex {} needs one to four bone influences'.format(vertex_index))
    total = sum(weight for index, weight in influences)
    if total <= 0:
        raise ValueError('Vertex {} has no non-zero skin weight'.format(vertex_index))
    return tuple(index for index, weight in influences), tuple(weight / total for index, weight in influences)
