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
import os
import xml.etree.ElementTree as ET


ENTITY_FIELDS = (
    'flags', 'guid', 'parentIndex', 'lodDist', 'childLodDist', 'lodLevel',
    'numChildren', 'priorityLevel', 'ambientOcclusionMultiplier',
    'artificialAmbientOcclusion', 'tintValue',
)
MAP_FIELDS = ('name', 'parent', 'flags', 'contentFlags')
MAP_EXTENTS = ('streamingExtentsMin', 'streamingExtentsMax', 'entitiesExtentsMin', 'entitiesExtentsMax')


#######################################################
# Read a value from a CodeWalker XML field.
#######################################################
def read_value(parent, name, default=None):
    item = parent.find(name)
    if item is None:
        return default
    value = item.get('value')
    if value is None:
        value = (item.text or '').strip()
    return value


#######################################################
def read_number(value, label):
    try:
        number = float(value)
    except (ValueError, TypeError) as error:
        raise ValueError('{} is not a number.'.format(label)) from error
    if not math.isfinite(number):
        raise ValueError('{} is not finite.'.format(label))
    return number


#######################################################
def read_vector(parent, name, axes):
    item = parent.find(name)
    if item is None:
        raise ValueError('An entity has no {}.'.format(name))
    return tuple(read_number(item.get(axis), '{} {}'.format(name, axis)) for axis in axes)


#######################################################
def read_entity(item, index):
    kind = item.get('type', 'CEntityDef')
    name = read_value(item, 'archetypeName')
    if not name:
        raise ValueError('Entity {} has no archetype name.'.format(index + 1))
    position = read_vector(item, 'position', ('x', 'y', 'z'))
    rotation = read_vector(item, 'rotation', ('x', 'y', 'z', 'w'))
    if sum(component * component for component in rotation) <= 1e-20:
        raise ValueError('Entity {} has a zero rotation.'.format(index + 1))
    scale_xy = read_number(read_value(item, 'scaleXY', '1'), 'scaleXY')
    scale_z = read_number(read_value(item, 'scaleZ', '1'), 'scaleZ')
    fields = {}
    for name in ENTITY_FIELDS:
        value = read_value(item, name)
        if value is not None:
            fields[name] = value
    handled = set(ENTITY_FIELDS + ('archetypeName', 'position', 'rotation', 'scaleXY', 'scaleZ'))
    other_fields = [child.tag for child in item if child.tag not in handled and
                    (len(child) or (child.text or '').strip() or child.attrib)]
    return {
        'index': index, 'kind': kind, 'name': read_value(item, 'archetypeName'),
        'position': position, 'rotation': rotation, 'scale': (scale_xy, scale_xy, scale_z),
        'fields': fields, 'other_fields': other_fields,
    }


#######################################################
def read_ymap_xml(filepath):
    try:
        root = ET.parse(os.fspath(filepath)).getroot()
    except (ET.ParseError, OSError) as error:
        raise ValueError('Could not read map XML: {}'.format(error)) from error
    if root.tag != 'CMapData':
        raise ValueError('This is not a CMapData XML map.')
    group = root.find('entities')
    if group is None:
        raise ValueError('The map has no entities section.')
    entities = []
    skipped = []
    for index, item in enumerate(group):
        if item.tag != 'Item':
            skipped.append(item.tag)
            continue
        kind = item.get('type', 'CEntityDef')
        if kind != 'CEntityDef':
            skipped.append(kind)
            continue
        entities.append(read_entity(item, index))
    fields = {}
    for name in MAP_FIELDS:
        value = read_value(root, name)
        if value is not None:
            fields[name] = value
    for name in MAP_EXTENTS:
        if root.find(name) is not None:
            fields[name] = read_vector(root, name, ('x', 'y', 'z'))
    handled = set(MAP_FIELDS + MAP_EXTENTS + ('entities',))
    other_sections = [item.tag for item in root if item.tag not in handled and
                      (len(item) or (item.text or '').strip() or item.attrib)]
    return {'source_path': os.fspath(filepath), 'fields': fields, 'entities': entities,
            'skipped': skipped, 'other_sections': other_sections}
