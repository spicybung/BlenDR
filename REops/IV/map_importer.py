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

import json
from collections import deque
from pathlib import Path

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper

from ...RELib.IV.ide import read_ide
from ...RELib.IV.imports import read_definition_folder, read_named_models
from ...RELib.IV.wpl import read_wpl, resolve_wpl
from .scene import (
    LOD_ITEMS, check_drawable, create_drawable, create_placement, create_report,
    new_data_list, remove_created_data, restore_selection, select_objects,
    set_definition_properties,
)
from .texture_images import load_embedded_images
from .map_effects import create_effect, read_effects


#######################################################
def import_definitions(context, document):
    effects = read_effects(document)
    selected = list(context.selected_objects)
    active = context.view_layer.objects.active
    created = new_data_list()
    try:
        collection = bpy.data.collections.new(name=Path(document['source_path']).name)
        created['collections'].append(collection)
        context.scene.collection.children.link(collection)
        collection['blendr_game'] = 'IV'
        collection['blendr_source'] = document['source_path']
        collection['blendr_texture_parents'] = json.dumps(document['texture_parents'], ensure_ascii=False)
        collection['blendr_definition_only'] = True
        for definition in document['definitions']:
            obj = bpy.data.objects.new(name=definition['name'], object_data=None)
            created['objects'].append(obj)
            collection.objects.link(obj)
            obj.empty_display_type = 'PLAIN_AXES'
            obj.empty_display_size = 0.5
            obj.hide_render = True
            obj['blendr_game'] = 'IV'
            obj['blendr_definition_only'] = True
            set_definition_properties(obj, definition)
        for effect in effects:
            create_effect(collection, effect, created)
        create_report(created, 'BlenDR IV definitions', {
            'source': document['source_path'], 'definition_count': len(document['definitions']),
            'effect_count': len(effects), 'warnings': [warning for warning in document['warnings']
                                                       if '2dfx records are preserved' not in warning],
        })
        select_objects(context, created['objects'])
    except Exception:
        remove_created_data(created)
        restore_selection(context, selected, active)
        raise
    return {'definition_count': len(document['definitions']), 'effect_count': len(effects), 'collection': collection}


#######################################################
def import_text_effects(context, document):
    effects = read_effects(document)
    selected = list(context.selected_objects)
    active = context.view_layer.objects.active
    created = new_data_list()
    try:
        collection = bpy.data.collections.new(name=Path(document['source_path']).name)
        created['collections'].append(collection)
        context.scene.collection.children.link(collection)
        collection['blendr_game'] = 'IV'
        collection['blendr_source'] = document['source_path']
        for effect in effects:
            create_effect(collection, effect, created)
        create_report(created, 'BlenDR IV effects', {
            'source': document['source_path'], 'effect_count': len(effects),
            'warnings': [warning for warning in document['warnings']
                         if '2dfx records are preserved' not in warning],
        })
        select_objects(context, created['objects'])
    except Exception:
        remove_created_data(created)
        restore_selection(context, selected, active)
        raise
    return {'effect_count': len(effects), 'collection': collection}


#######################################################
def choose_visible_instances(instances, available_hashes):
    children = [[] for instance in instances]
    for index, instance in enumerate(instances):
        if instance['index'] != index:
            raise ValueError("The placement indices are not in their original order.")
        target = instance['lod_index']
        if target < -1 or target >= len(instances):
            raise ValueError("A placement has an out-of-range LOD link.")
        if target != -1:
            children[target].append(index)

    remaining = [len(items) for items in children]
    pending = deque(index for index, count in enumerate(remaining) if count == 0)
    covered = {}
    while pending:
        index = pending.popleft()
        own_model = instances[index]['model_hash'] in available_hashes
        child_models = bool(children[index]) and all(covered[child] for child in children[index])
        covered[index] = own_model or child_models
        parent = instances[index]['lod_index']
        if parent != -1:
            remaining[parent] -= 1
            if remaining[parent] == 0:
                pending.append(parent)
    if len(covered) != len(instances):
        raise ValueError("The placement LOD links contain a cycle.")

    visible = set()
    pending = [index for index, instance in enumerate(instances) if instance['lod_index'] == -1]
    while pending:
        index = pending.pop()
        if children[index] and all(covered[child] for child in children[index]):
            pending.extend(children[index])
        elif instances[index]['model_hash'] in available_hashes or not children[index]:
            visible.add(index)
        else:
            pending.extend(children[index])
    return visible


#######################################################
def import_placements(context, placement, models=None, model_report=None, hide_lods=True, flip_v=False):
    models = {} if models is None else models
    for drawable in models.values():
        check_drawable(drawable)
    visible = choose_visible_instances(placement['instances'], set(models)) if hide_lods else set(range(len(placement['instances'])))
    selected = list(context.selected_objects)
    active = context.view_layer.objects.active
    created = new_data_list()
    try:
        embedded = load_embedded_images(models.values(), created['images'])
        collection = bpy.data.collections.new(name=Path(placement['source_path']).name)
        created['collections'].append(collection)
        context.scene.collection.children.link(collection)
        collection['blendr_game'] = 'IV'
        collection['blendr_source'] = placement['source_path']
        collection['blendr_wpl_version'] = placement['version']
        collection['blendr_section_counts'] = placement['section_counts']
        collection['blendr_unknown_sections'] = json.dumps(placement['unknown_sections'])
        collection['blendr_unknown_data_hex'] = placement['unknown_data'].hex()
        collection['blendr_raw_header_hex'] = placement['raw_header'].hex()
        model_collections = {}
        definitions = {instance['model_hash']: instance['definition'] for instance in placement['instances'] if instance.get('definition') is not None}
        for name_hash, drawable in models.items():
            if name_hash in definitions:
                drawable = dict(drawable)
                drawable['definition_name'] = definitions[name_hash]['name']
            model_collections[name_hash] = create_drawable(context, drawable, created, link=False, flip_v=flip_v)
        objects = []
        linked_count = 0
        for instance in placement['instances']:
            model_collection = model_collections.get(instance['model_hash'])
            obj = create_placement(collection, instance, created, model_collection=model_collection)
            obj['blendr_source'] = placement['source_path']
            objects.append(obj)
            if model_collection is not None:
                linked_count += 1
        context.view_layer.update()
        for instance, obj in zip(placement['instances'], objects):
            lod_index = instance['lod_index']
            if lod_index != -1:
                obj['blendr_lod_object'] = objects[lod_index].name
            obj['blendr_is_lod'] = bool(instance['lod_children'])
            if instance['index'] not in visible:
                obj.hide_set(True)
                obj.hide_render = True
        missing = []
        for instance in placement['instances']:
            if instance['model_hash'] not in model_collections:
                missing.append({'index': instance['index'], 'name': instance.get('model_name', ''), 'hash': f"{instance['model_hash']:08X}"})
        report = {
            'source': placement['source_path'],
            'placement_count': len(objects),
            'resolved_definition_count': placement.get('resolved_count', 0),
            'linked_model_instances': linked_count,
            'unique_models_loaded': len(model_collections),
            'visible_model_instances': sum(instance['index'] in visible and instance['model_hash'] in model_collections for instance in placement['instances']),
            'visible_missing_markers': sum(instance['index'] in visible and instance['model_hash'] not in model_collections for instance in placement['instances']),
            'lod_selection': 'highest_available' if hide_lods else 'all',
            'missing_models': missing,
            'unresolved_definitions': placement.get('unresolved_instances', []),
            'unknown_sections': placement['unknown_sections'],
            'unknown_data_bytes': len(placement['unknown_data']),
            'warnings': placement['warnings'],
            'model_loading': model_report,
            'embedded_textures': embedded,
        }
        create_report(created, 'BlenDR IV placement report', report)
        select_objects(context, [obj for obj in objects if not obj.hide_get()])
    except Exception:
        remove_created_data(created)
        restore_selection(context, selected, active)
        raise
    return {'placement_count': len(objects), 'linked_count': linked_count, 'missing_count': len(missing), 'collection': collection, 'objects': objects}


#######################################################
class IMPORT_OT_ide_definitions(Operator, ImportHelper):
    """Read IV item definitions and keep their original metadata"""
    bl_idname = "import_scene.iv_ide"
    bl_label = "Import RAGE IV Item Definitions"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.ide'

    filter_glob: StringProperty(default='*.ide', options={'HIDDEN'})

    def execute(self, context):
        try:
            document = read_ide(self.filepath)
            result = import_definitions(context, document)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.report({'INFO'}, f"Imported {result['definition_count']} definitions and {result['effect_count']} effects")
        return {'FINISHED'}


#######################################################
class IMPORT_OT_ipl_effects(Operator, ImportHelper):
    """Import effects from a text IPL"""
    bl_idname = 'import_scene.iv_ipl_effects'
    bl_label = 'Import RAGE IV IPL Effects'
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.ipl'

    filter_glob: StringProperty(default='*.ipl', options={'HIDDEN'})

    def execute(self, context):
        try:
            document = read_ide(self.filepath)
            result = import_text_effects(context, document)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.report({'INFO'}, 'Imported {} effects'.format(result['effect_count']))
        return {'FINISHED'}


#######################################################
class IMPORT_OT_wpl_placements(Operator, ImportHelper):
    """Import IV placements and link models with verified matching names or hashes"""
    bl_idname = "import_scene.iv_wpl"
    bl_label = "Import RAGE IV Placements"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.wpl'

    filter_glob: StringProperty(default='*.wpl', options={'HIDDEN'})
    ide_path: StringProperty(name='IDE File', description='Leave blank to read IDE files beside the WPL', subtype='FILE_PATH', default='')
    model_folder: StringProperty(name='Models Folder', description='Folder containing named WDR, WDD or WFT files; blank uses the WPL folder', subtype='DIR_PATH', default='')
    img_path: StringProperty(name='IMG File', description='Leave blank to use the IMG with the same basename as the WPL, if present', subtype='FILE_PATH', default='')
    load_models: BoolProperty(name='Load Matching Models', description='Link available named models; preserve missing models as placement markers', default=True)
    hide_lods: BoolProperty(name='Use Available LODs', description='Show finer models when the whole branch is available; otherwise keep an available LOD replacement visible', default=True)
    lod: EnumProperty(name='Model Detail Level', items=LOD_ITEMS, default='0')
    flip_v: BoolProperty(name='Flip UV V', default=False)

    def draw(self, context):
        self.layout.prop(self, 'ide_path')
        self.layout.prop(self, 'load_models')
        column = self.layout.column()
        column.enabled = self.load_models
        column.prop(self, 'model_folder')
        column.prop(self, 'img_path')
        column.prop(self, 'lod')
        column.prop(self, 'flip_v')
        self.layout.prop(self, 'hide_lods')

    def execute(self, context):
        try:
            source = Path(self.filepath)
            definitions = read_definition_folder(source.parent, explicit_path=self.ide_path)
            placement = resolve_wpl(read_wpl(source), definitions)
            models = {}
            model_report = None
            if self.load_models:
                folder = Path(self.model_folder) if self.model_folder else source.parent
                img = self.img_path
                if not img:
                    companions = [path for path in source.parent.iterdir() if path.is_file() and path.suffix.lower() == '.img' and path.stem.casefold() == source.stem.casefold()]
                    if len(companions) == 1:
                        img = str(companions[0])
                wanted = {instance['model_hash'] for instance in placement['instances']}
                models, model_report = read_named_models(folder, wanted, lod=int(self.lod), archive_path=img)
            result = import_placements(context, placement, models, model_report, hide_lods=self.hide_lods, flip_v=self.flip_v)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        level = {'WARNING'} if result['missing_count'] else {'INFO'}
        self.report(level, f"Imported {result['placement_count']} placements: {result['linked_count']} linked, {result['missing_count']} missing-model markers")
        return {'FINISHED'}


classes = (IMPORT_OT_ide_definitions, IMPORT_OT_ipl_effects, IMPORT_OT_wpl_placements)


#######################################################
def register():
    for cls in classes:
        bpy.utils.register_class(cls)


#######################################################
def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
