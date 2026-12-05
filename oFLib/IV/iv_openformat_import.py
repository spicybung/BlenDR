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

"""Read GTA IV openFormats drawable meshes into editable Blender geometry."""
import math


def read_blocks(filepath):
    with open(filepath, encoding='utf-8-sig') as stream:
        lines = [line.strip() for line in stream if line.strip() and not line.lstrip().startswith('//')]
    if not lines or not lines[0].startswith('Version '):
        raise ValueError('Missing openFormats Version header.')
    root = {'header': lines[0], 'items': []}
    stack = [root]
    pending = None
    body = lines[1:]
    if body and body[0] == '{':
        if body[-1] != '}':
            raise ValueError('Unclosed openFormats root block.')
        body = body[1:-1]
    for line in body:
        if line == '{':
            if pending is None:
                raise ValueError('Unexpected opening brace in openFormats file.')
            node = {'header': pending, 'items': []}
            stack[-1]['items'].append(node)
            stack.append(node)
            pending = None
        elif line == '}':
            if pending is not None:
                stack[-1]['items'].append(pending)
                pending = None
            if len(stack) == 1:
                raise ValueError('Unexpected closing brace in openFormats file.')
            stack.pop()
        else:
            if pending is not None:
                stack[-1]['items'].append(pending)
            pending = line
    if pending is not None:
        stack[-1]['items'].append(pending)
    if len(stack) != 1:
        raise ValueError('Unclosed openFormats block.')
    return root


def child_blocks(node, tag):
    return [item for item in node['items'] if isinstance(item, dict) and item['header'].split()[0].lower() == tag.lower()]


def walk_blocks(node, tag):
    for item in node['items']:
        if isinstance(item, dict):
            if item['header'].split()[0].lower() == tag.lower():
                yield item
            yield from walk_blocks(item, tag)


def parse_vector(text, count, field):
    try:
        values = tuple(float(value) for value in text.split())
    except ValueError as error:
        raise ValueError(f'Invalid {field}.') from error
    if len(values) != count or not all(math.isfinite(value) for value in values):
        raise ValueError(f'Invalid {field}.')
    return values


#######################################################
def parse_skeleton(filepath):
    root = read_blocks(filepath)
    if root['header'].split() != ['Version', '107', '11']:
        raise ValueError('Unsupported IV OpenFormats skeleton version.')

    # Bone indices address the skin slots, while IDs identify the bones.
    bones = []
    names = set()
    indices = set()
    identifiers = set()

    def read_bone(node, parent_index):
        header = node['header'].split()
        if len(header) != 2:
            raise ValueError('A skeleton bone has an invalid name.')
        name = header[1]
        if name in names:
            raise ValueError('The skeleton contains duplicate bone names.')
        fields = {}
        for entry in node['items']:
            if isinstance(entry, str):
                parts = entry.split(None, 1)
                key = parts[0].lower()
                if key in fields:
                    raise ValueError('Bone {} repeats {}.'.format(name, parts[0]))
                fields[key] = parts[1] if len(parts) > 1 else ''
        try:
            index = int(fields['index'])
            identifier = int(fields['id'])
            mirror = int(fields.get('mirror', fields['index']))
            offset = parse_vector(fields['localoffset'], 3, 'bone local offset')
            quaternion = parse_vector(fields['rotationquaternion'], 4, 'bone quaternion')
        except (KeyError, ValueError) as error:
            raise ValueError('Bone {} has invalid required fields.'.format(name)) from error
        if not 0 <= index <= 255 or not 0 <= identifier <= 65535:
            raise ValueError('Bone {} has an out-of-range index or ID.'.format(name))
        if index in indices or identifier in identifiers:
            raise ValueError('The skeleton contains duplicate bone indices or IDs.')
        if sum(component * component for component in quaternion) < 1e-12:
            raise ValueError('Bone {} has a zero quaternion.'.format(name))
        scale = parse_vector(fields.get('scale', '0 0 0'), 3, 'bone scale')
        if any(abs(value) > 1e-6 for value in scale):
            raise ValueError('Bone {} has a scaled rest transform, which is not supported.'.format(name))
        for field in ('orient', 'sorient', 'transmin', 'transmax', 'rotmin', 'rotmax'):
            if field in fields:
                parse_vector(fields[field], 3, 'bone ' + field)
        bone = {'name': name, 'index': index, 'id': identifier, 'mirror': mirror,
                'parent_index': parent_index, 'offset': offset, 'quaternion': quaternion,
                'flags': fields.get('flags', '').split(), 'fields': fields}
        bones.append(bone)
        names.add(name)
        indices.add(index)
        identifiers.add(identifier)
        children = child_blocks(node, 'Children')
        if len(children) > 1:
            raise ValueError('Bone {} has multiple child lists.'.format(name))
        if children:
            parts = children[0]['header'].split()
            descendants = child_blocks(children[0], 'bone')
            if len(parts) != 2 or int(parts[1]) != len(descendants):
                raise ValueError('Bone {} has an invalid child count.'.format(name))
            for child in descendants:
                read_bone(child, index)

    # Check the hierarchy, the stored bone count, and the mirror indices.
    root_bones = child_blocks(root, 'bone')
    if len(root_bones) != 1:
        raise ValueError('The IV skeleton needs exactly one root bone.')
    read_bone(root_bones[0], None)
    if indices != set(range(len(bones))):
        raise ValueError('The skeleton bone indices are not contiguous.')
    for bone in bones:
        if bone['mirror'] not in indices:
            raise ValueError('Bone {} has an invalid mirror index.'.format(bone['name']))
    declared = [line.split() for line in root['items'] if isinstance(line, str) and line.lower().startswith('numbones ')]
    if len(declared) != 1 or len(declared[0]) != 2 or int(declared[0][1]) != len(bones):
        raise ValueError('The skeleton bone count does not match its hierarchy.')
    flags = [line.split()[1:] for line in root['items'] if isinstance(line, str) and line.split() and line.split()[0].lower() == 'flags']
    return {'bones': bones, 'flags': flags[0] if flags else []}


def parse_mesh(filepath):
    root = read_blocks(filepath)
    version = root['header'].split()
    if len(version) < 3 or version[1] != '11' or version[2] not in ('12', '13'):
        raise ValueError('Unsupported IV openFormats mesh version (expected Version 11 12 or 11 13).')
    skinned = any(item.split()[:2] == ['Skinned', '1'] for item in root['items'] if isinstance(item, str))
    primitives = []
    for material in walk_blocks(root, 'Mtl'):
        parts = material['header'].split()
        if len(parts) < 2:
            raise ValueError('Material block has no shader index.')
        material_index = int(parts[1])
        for primitive in child_blocks(material, 'Prim'):
            idx_nodes = child_blocks(primitive, 'Idx')
            vert_nodes = child_blocks(primitive, 'Verts')
            if len(idx_nodes) != 1 or len(vert_nodes) != 1:
                raise ValueError('Each primitive must contain one Idx and one Verts block.')
            index_node, vertex_node = idx_nodes[0], vert_nodes[0]
            indices = [int(value) for line in index_node['items'] if isinstance(line, str) for value in line.split()]
            count = int(index_node['header'].split()[1])
            if len(indices) != count or count % 3:
                raise ValueError('Index count does not match the triangle data.')
            vertices, normals, colors, tangents, uvs, weights, bones = [], [], [], [], [], [], []
            uv_count = 2 if skinned else 6
            for line in vertex_node['items']:
                if not isinstance(line, str):
                    raise ValueError('Unexpected nested vertex block.')
                segments = line.split('/')
                required = 6 + uv_count if skinned else 4 + uv_count
                if len(segments) != required:
                    raise ValueError('Unexpected vertex component count.')
                vertices.append(parse_vector(segments[0], 3, 'position'))
                normals.append(parse_vector(segments[1], 3, 'normal'))
                offset = 2
                if skinned:
                    skin_weights = tuple(float(v) for v in segments[2].split())
                    skin_bones = tuple(int(v) for v in segments[3].split())
                    if len(skin_weights) != len(skin_bones) or not all(math.isfinite(v) for v in skin_weights):
                        raise ValueError('Invalid skin weights or bone indices.')
                    weights.append(skin_weights)
                    bones.append(skin_bones)
                    offset = 4
                bgra = parse_vector(segments[offset], 4, 'color')
                colors.append((bgra[2] / 255, bgra[1] / 255, bgra[0] / 255, bgra[3] / 255))
                tangents.append(parse_vector(segments[offset + 1], 4 if version[2] == '13' else 3, 'tangent'))
                uvs.append([parse_vector(segment, 2, 'UV coordinate') for segment in segments[offset + 2:]])
            skin_counts = [len(value) for value in weights]
            if skin_counts:
                max_influences = max(skin_counts)
                weights = [value + (0.0,) * (max_influences - len(value)) for value in weights]
                bones = [value + (0,) * (max_influences - len(value)) for value in bones]
            if len(vertices) != int(vertex_node['header'].split()[1]):
                raise ValueError('Vertex count does not match the vertex data.')
            if any(index < 0 or index >= len(vertices) for index in indices):
                raise ValueError('Triangle index outside the vertex list.')
            primitives.append({'material_index': material_index, 'vertices': vertices,
                               'faces': [tuple(indices[i:i + 3]) for i in range(0, len(indices), 3)],
                               'normals': normals, 'color_layers': [colors], 'tangents': tangents,
                               'uv_layers': [[value[layer] for value in uvs] for layer in range(uv_count)],
                               'blend_weights': weights, 'blend_indices': bones, 'skin_counts': skin_counts})
    if not primitives:
        raise ValueError('The mesh contains no material primitives.')
    return primitives
