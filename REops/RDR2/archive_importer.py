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

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper

from ...RELib.RDR2.rpf8 import inspect_archive, read_archive_resource, read_archive_tree, read_directory, read_header
from ...RELib.RDR2.texture import read_dictionary
from .native_importer import read_models
from .texture_importer import attach_images, import_images
from .xml_importer import DETAIL_LEVELS, import_drawables


#######################################################
# Show archive details without changing the supplied file.
#######################################################
class IMPORT_OT_rdr2_archive_info(Operator, ImportHelper):
    """Inspect an RDR2 archive and its directory"""
    bl_idname = 'import_scene.blendr_rdr2_archive_info'
    bl_label = 'Inspect Red Dead Redemption 2 Archive'
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.rpf'
    filter_glob: StringProperty(default='*.rpf', options={'HIDDEN'})
    find_nested: BoolProperty(name='Find Embedded Archive Headers', default=False,
                              description='Scan for possible embedded archive headers')

    def draw(self, context):
        self.layout.prop(self, 'find_nested')

    def execute(self, context):
        try:
            result = inspect_archive(self.filepath, self.find_nested)
        except (OSError, ValueError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        header = result['header']
        lines = ['RDR2 archive', 'File: ' + result['source_path'],
                 'Size: {} bytes'.format(result['file_size']),
                 'Directory entries: {}'.format(header['entry_count']),
                 'Directory tag: 0x{:02X}'.format(header['directory_tag']),
                 'Platform: 0x{:02X}'.format(header['platform'])]
        if header['directory_encrypted']:
            lines.append('Directory is encrypted; entries cannot be read yet.')
        else:
            lines.append('Directory is readable.')
            for item in result['entries']:
                name = '{:08X}{}'.format(item['name_hash'], item['extension'])
                lines.append('{}  offset 0x{:X}  size {}  compression {}  encrypted {}'.format(
                    name, item['offset'], item['stored_size'], item['compression'],
                    'yes' if item['encryption_key'] != 0xFF else 'no'))
        if self.find_nested:
            lines.append('')
            lines.append('Possible embedded archive headers: {}'.format(len(result['possible_headers'])))
            lines.append('These are header locations, not decoded directory entries.')
            for item in result['possible_headers']:
                lines.append('Offset 0x{:X}  entries {}  tag 0x{:02X}{}'.format(
                    item['offset'], item['entry_count'], item['directory_tag'],
                    '  encrypted' if item['directory_encrypted'] else ''))
        report = bpy.data.texts.new('BlenDR RDR2 archive report')
        report.write('\n'.join(lines) + '\n')
        if header['directory_encrypted']:
            self.report({'WARNING'}, 'The archive directory is encrypted; see the archive report.')
        else:
            self.report({'INFO'}, 'Read {} archive entries; see the archive report.'.format(len(result['entries'])))
        return {'FINISHED'}


#######################################################
# Import supported resources from a readable archive directory.
#######################################################
class IMPORT_OT_rdr2_archive(Operator, ImportHelper):
    """Import readable model and texture resources from an RDR2 archive"""
    bl_idname = 'import_scene.blendr_rdr2_archive'
    bl_label = 'Import Red Dead Redemption 2 Archive'
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.rpf'
    filter_glob: StringProperty(default='*.rpf', options={'HIDDEN'})
    name_hash: StringProperty(name='Name Hash', default='',
                              description='Optional eight-digit hexadecimal name hash')
    detail_level: EnumProperty(name='Detail Level', items=DETAIL_LEVELS, default='high')
    import_textures: BoolProperty(name='Import Textures', default=True)
    independent_kraken: BoolProperty(name='Read Compressed Parts Separately', default=False,
                                     description='Read each compressed part separately if the model needs it')
    include_nested: BoolProperty(name='Include Archives Inside This One', default=True,
                                 description='Read supported archives inside this archive')
    entry_limit: IntProperty(name='Import Limit', default=0, min=0,
                             description='Limit the number of model and texture resources; zero imports all')

    def draw(self, context):
        self.layout.prop(self, 'name_hash')
        self.layout.prop(self, 'detail_level')
        self.layout.prop(self, 'import_textures')
        self.layout.prop(self, 'independent_kraken')
        self.layout.prop(self, 'include_nested')
        self.layout.prop(self, 'entry_limit')

    def execute(self, context):
        try:
            selected_hash = self.name_hash.strip()
            if selected_hash:
                if len(selected_hash) != 8 or any(c not in '0123456789abcdefABCDEF' for c in selected_hash):
                    raise ValueError('Enter an eight-digit hexadecimal name hash.')
                selected_hash = int(selected_hash, 16)
            else:
                selected_hash = None
            stream = open(self.filepath, 'rb')
            with stream:
                header = read_header(stream)
                if self.include_nested:
                    entries, errors = read_archive_tree(stream, header)
                else:
                    entries = read_directory(stream, header)
                    errors = []
                entries = [entry for entry in entries if entry['resource'] and
                           entry['extension'] in ('.ydr', '.ydd', '.yft', '.ytd') and
                           (selected_hash is None or entry['name_hash'] == selected_hash)]
                entries.sort(key=lambda entry: entry['extension'] != '.ytd')
                if not self.import_textures:
                    entries = [entry for entry in entries if entry['extension'] != '.ytd']
                if not entries:
                    if errors:
                        report = bpy.data.texts.new('BlenDR RDR2 archive import report')
                        report.write('\n'.join(errors) + '\n')
                        raise ValueError(errors[0])
                    raise ValueError('No matching model or texture resources were found.')
                if self.entry_limit:
                    entries = entries[:self.entry_limit]
                part_count = 0
                image_count = 0
                for entry in entries:
                    name = '{:08X}{}'.format(entry['name_hash'], entry['extension'])
                    display_name = entry.get('archive_path', '')
                    display_name = display_name + '/' + name if display_name else name
                    data_names = ('objects', 'collections', 'meshes', 'materials', 'armatures', 'images')
                    previous = {name: set(getattr(bpy.data, name)) for name in data_names}
                    new_images = 0
                    try:
                        resource = read_archive_resource(stream, entry, self.filepath + ':' + display_name,
                                                         independent_kraken=self.independent_kraken)
                        if entry['extension'] == '.ytd':
                            textures, warnings = read_dictionary(resource)
                            images, image_warnings = import_images(textures)
                            new_images += len(images)
                            warnings.extend(image_warnings)
                        else:
                            drawables, warnings = read_models(name, resource=resource)
                            if not drawables:
                                raise ValueError('This resource has no supported drawables.')
                            if self.import_textures:
                                from ...RELib.RDR2.native_materials import read_embedded_textures
                                groups = {item.get('shader_group_pointer', 0) for item in drawables}
                                for group in groups:
                                    if group:
                                        try:
                                            textures, texture_warnings = read_embedded_textures(resource, group)
                                            images, image_warnings = import_images(textures)
                                            new_images += len(images)
                                            warnings.extend(texture_warnings)
                                            warnings.extend(image_warnings)
                                        except (OSError, ValueError, TypeError, RuntimeError) as error:
                                            warnings.append('Embedded textures: ' + str(error))
                            part_count += import_drawables(context, drawables, self.detail_level)
                        image_count += new_images
                        errors.extend('{}: {}'.format(display_name, warning) for warning in warnings)
                    except (OSError, ValueError, TypeError, RuntimeError, ImportError) as error:
                        for data_name in data_names:
                            collection = getattr(bpy.data, data_name)
                            for item in set(collection) - previous[data_name]:
                                collection.remove(item, do_unlink=True)
                        errors.append('{}: {}'.format(display_name, error))
                if image_count:
                    attach_images()
                if errors:
                    report = bpy.data.texts.new('BlenDR RDR2 archive import report')
                    report.write('\n'.join(errors) + '\n')
                if not part_count and not image_count:
                    raise ValueError(errors[0] if errors else 'No supported resources were imported.')
        except (OSError, ValueError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.report({'WARNING'} if errors else {'INFO'},
                    'Imported {} geometry parts and {} images{}'.format(
                        part_count, image_count, '; see the archive import report' if errors else ''))
        return {'FINISHED'}


classes = (IMPORT_OT_rdr2_archive_info, IMPORT_OT_rdr2_archive)


#######################################################
def register():
    for cls in classes:
        bpy.utils.register_class(cls)


#######################################################
def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
