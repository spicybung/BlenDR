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
from pathlib import Path

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, StringProperty
from bpy.types import Operator, OperatorFileListElement
from bpy_extras.io_utils import ImportHelper

from ...RELib.RDR2.resource import read_resource
from .texture_importer import import_images
from .xml_importer import DETAIL_LEVELS, import_drawables


#######################################################
# Read a drawable, dictionary or fragment from its own resource data.
#######################################################
def read_models(filepath, allow_decrypted=False, resource=None, independent_kraken=False):
    source = Path(filepath)
    extension = source.suffix.lower()
    if extension not in ('.ydr', '.ydd', '.yft'):
        raise ValueError('Choose a YDR, YDD or YFT file.')
    if resource is None:
        resource = read_resource(os.fspath(source), allow_decrypted=allow_decrypted,
                                 independent_kraken=independent_kraken)
    if extension == '.ydr':
        from ...RELib.RDR2.drawable import read_drawable
        drawable = read_drawable(resource, name=source.stem)
        drawables = [drawable]
        warnings = []
    elif extension == '.ydd':
        from ...RELib.RDR2.native_containers import read_ydd
        drawables, warnings = read_ydd(resource)
    else:
        from ...RELib.RDR2.native_containers import read_yft
        drawables, warnings = read_yft(resource)
    warnings = list(warnings)
    for drawable in drawables:
        warnings.extend(drawable.get('warnings', []))
    return drawables, warnings


#######################################################
class IMPORT_OT_rdr2_native(Operator, ImportHelper):
    """Import an extracted Red Dead Redemption 2 model"""
    bl_idname = 'import_scene.blendr_rdr2_native'
    bl_label = 'Import Red Dead Redemption 2 Model'
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.ydr'
    filter_glob: StringProperty(default='*.ydr;*.ydd;*.yft', options={'HIDDEN'})
    files: CollectionProperty(type=OperatorFileListElement, options={'HIDDEN', 'SKIP_SAVE'})
    directory: StringProperty(subtype='DIR_PATH', options={'HIDDEN', 'SKIP_SAVE'})
    detail_level: EnumProperty(name='Detail Level', items=DETAIL_LEVELS, default='high')
    allow_decrypted: BoolProperty(
        name='Already Decrypted', default=False,
        description='The extracted resource is decrypted even though its header retains encryption flags')
    import_textures: BoolProperty(
        name='Import Embedded Textures', default=True,
        description='Import textures stored inside the drawable')
    independent_kraken: BoolProperty(
        name='Read Compressed Parts Separately', default=False,
        description='Read each compressed part separately if the model needs it')
    decrypt_encrypted: BoolProperty(
        name='Decrypt Encrypted Models', default=False,
        description='Use the selected selected decryption files to decrypt model data')
    cipher_source: EnumProperty(
        name='Decryption Files', default='EXE',
        items=(('EXE', 'RDR2 Executable', 'Read supported cipher tables from the executable'),
               ('FILES', 'Separate Files', 'Use separate cipher context and initial value files')))
    rdr2_executable: StringProperty(name='RDR2 Executable', subtype='FILE_PATH')
    cipher_context: StringProperty(name='Cipher Context', subtype='FILE_PATH')
    cipher_iv: StringProperty(name='Initial Value', subtype='FILE_PATH')
    cipher_key: StringProperty(name='Key File', subtype='FILE_PATH')
    cipher_key_id: StringProperty(name='Key ID (Hex)', default='',
                                  description='The hexadecimal key ID for the selected key file')

    def draw(self, context):
        self.layout.prop(self, 'detail_level')
        self.layout.prop(self, 'import_textures')
        self.layout.prop(self, 'allow_decrypted')
        self.layout.prop(self, 'independent_kraken')
        self.layout.prop(self, 'decrypt_encrypted')
        if self.decrypt_encrypted:
            self.layout.prop(self, 'cipher_source')
            if self.cipher_source == 'EXE':
                self.layout.prop(self, 'rdr2_executable')
            else:
                self.layout.prop(self, 'cipher_context')
                self.layout.prop(self, 'cipher_iv')
            self.layout.prop(self, 'cipher_key')
            self.layout.prop(self, 'cipher_key_id')

    def execute(self, context):
        cipher_material = None
        if self.decrypt_encrypted:
            try:
                if self.allow_decrypted:
                    raise ValueError('Choose either encrypted or already decrypted model data.')
                try:
                    key_id = int(self.cipher_key_id.strip(), 16)
                except ValueError as error:
                    raise ValueError('Enter the RDR2 key ID in hexadecimal.') from error
                if not 0 <= key_id < 255:
                    raise ValueError('The RDR2 key ID must be between 00 and FE.')
                from ...RELib.RDR2.encryption import BLOCK_SIZE, CONTEXT_SIZE, KEY_SIZE

                def read_material(path, expected_size, label):
                    if not path:
                        raise ValueError('Choose the RDR2 {} file.'.format(label))
                    with open(bpy.path.abspath(path), 'rb') as source:
                        data = source.read(expected_size + 1)
                    if len(data) != expected_size:
                        raise ValueError('The RDR2 {} file has an invalid size.'.format(label))
                    return data

                key = read_material(self.cipher_key, KEY_SIZE, 'key')
                if self.cipher_source == 'EXE':
                    if not self.rdr2_executable:
                        raise ValueError('Choose the RDR2 executable.')
                    from ...RELib.RDR2.tfit2_executable import read_context_executable
                    cipher_context, iv = read_context_executable(bpy.path.abspath(self.rdr2_executable))
                else:
                    cipher_context = read_material(self.cipher_context, CONTEXT_SIZE, 'cipher context')
                    iv = read_material(self.cipher_iv, BLOCK_SIZE, 'initial value')
                cipher_material = {'key_id': key_id, 'key': key, 'context': cipher_context, 'iv': iv}
            except (OSError, ValueError) as error:
                self.report({'ERROR'}, str(error))
                return {'CANCELLED'}
        folder = Path(self.directory) if self.directory else Path(self.filepath).parent
        sources = [folder / item.name for item in self.files] if self.files else [Path(self.filepath)]
        messages = []
        count = 0
        imported = 0
        for source in sources:
            previous_collections = set(bpy.data.collections)
            previous_objects = set(bpy.data.objects)
            previous_images = set(bpy.data.images)
            try:
                resource = read_resource(str(source), allow_decrypted=self.allow_decrypted,
                                         independent_kraken=self.independent_kraken,
                                         cipher_material=cipher_material)
                drawables, warnings = read_models(str(source), self.allow_decrypted, resource)
                if not drawables:
                    raise ValueError('This file has no supported drawables.')
                if self.import_textures:
                    from ...RELib.RDR2.native_materials import read_embedded_textures
                    groups = {drawable.get('shader_group_pointer', 0) for drawable in drawables}
                    for group in groups:
                        if not group:
                            continue
                        try:
                            textures, texture_warnings = read_embedded_textures(resource, group)
                            warnings.extend(texture_warnings)
                            images, image_warnings = import_images(textures)
                            warnings.extend(image_warnings)
                        except (OSError, ValueError, TypeError, RuntimeError) as error:
                            warnings.append('Embedded textures: ' + str(error))
                part_count = import_drawables(context, drawables, self.detail_level)
            except (OSError, ValueError, TypeError, RuntimeError, ImportError) as error:
                for image in set(bpy.data.images) - previous_images:
                    bpy.data.images.remove(image, do_unlink=True)
                messages.append('{}: {}'.format(source.name, error))
                continue
            count += part_count
            imported += 1
            for collection in set(bpy.data.collections) - previous_collections:
                for key in ('blendr_rdr2_skeleton_warning', 'blendr_rdr2_fragment_warning'):
                    if collection.get(key):
                        warnings.append(str(collection[key]))
            for obj in set(bpy.data.objects) - previous_objects:
                for key in ('blendr_rdr2_normal_warning', 'blendr_rdr2_skin_warning'):
                    if obj.get(key):
                        warnings.append(str(obj[key]))
            messages.extend('{}: {}'.format(source.name, warning) for warning in dict.fromkeys(warnings))
        if not imported:
            if len(messages) > 1:
                report = bpy.data.texts.new('BlenDR RDR2 model import report')
                report.write('\n'.join(messages) + '\n')
                self.report({'ERROR'}, 'No models were imported; see the model import report.')
            else:
                self.report({'ERROR'}, messages[0] if messages else 'No model files were selected.')
            return {'CANCELLED'}
        if messages:
            report = bpy.data.texts.new('BlenDR RDR2 model import report')
            report.write('\n'.join(messages) + '\n')
        self.report({'WARNING'} if messages else {'INFO'},
                    'Imported {} drawable geometry parts from {} files{}'.format(
                        count, imported, '; see the model import report' if messages else ''))
        return {'FINISHED'}


classes = (IMPORT_OT_rdr2_native,)


#######################################################
def register():
    for cls in classes:
        bpy.utils.register_class(cls)


#######################################################
def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
