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
import bpy

from bpy.types import Operator
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from ...RELib.IV.imports import read_model_file
from .scene import LOD_ITEMS, import_drawables

#######################################################
class IMPORT_OT_wdr_reader(Operator, ImportHelper):
    bl_idname = "import_scene.wdr_reader"
    bl_label = "Import RAGE IV Drawable (.wdr)"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = ".wdr"
    #######################################################
    filter_glob: StringProperty(default="*.wdr;*.rsc", options={'HIDDEN'})

    lod: EnumProperty(name="Detail Level", items=LOD_ITEMS, default='0')
    flip_v: BoolProperty(name="Flip UV V", description="Flip the vertical texture coordinate for Blender images", default=False)

    def draw(self, context):
        self.layout.prop(self, 'lod')
        self.layout.prop(self, 'flip_v')

    def execute(self, context):
        try:
            drawables = read_model_file(self.filepath, lod=int(self.lod))
            result = import_drawables(context, drawables, flip_v=self.flip_v)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        if result.get('skeleton_warnings'):
            self.report({'WARNING'}, 'Geometry imported, but the skeleton was not reconstructed: ' + result['skeleton_warnings'][0])
        elif result.get('geometry_warnings'):
            self.report({'WARNING'}, 'Geometry imported with an issue: ' + result['geometry_warnings'][0])
        else:
            self.report({'INFO'}, f"Imported {os.path.basename(self.filepath)} ({result['geometry_count']} geometries)")
        return {'FINISHED'}



#######################################################
def register():
    bpy.utils.register_class(IMPORT_OT_wdr_reader)


#######################################################
def unregister():
    bpy.utils.unregister_class(IMPORT_OT_wdr_reader)
