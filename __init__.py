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

bl_info = {
    "name": "BlenDR",
    "author": "spicybung",
    "version": (0, 1, 0),   # Not out yet!
    "blender": (2, 90, 0),
    "location": "File > Import/Export > BlenDR",
    "description": "Tools for editing RAGE Engine & openFormat file formats",
    "category": "Import-Export"
}

import bpy

from bpy.types import Menu

from .REops.IV import wdd_importer, wdr_exporter
from .REops.IV import wdr_importer
from .REops.VI import zdr_importer
from .REops.IV import archive_importer, map_importer, texture_importer, panels
from .REops.RDR2 import native_importer as rdr2_model_importer, texture_importer as rdr2_texture_importer, xml_importer as rdr2_xml_importer, ymap_importer
from .REops.RDR2 import archive_importer as rdr2_archive_importer
from .oFOps.IV import import_iv_mesh_odr, export_iv_mesh_odr


class BLENDR_MT_import_iv(Menu):
    bl_idname = "BLENDR_MT_import_iv"
    bl_label = "GTA IV"

    def draw(self, context):
        layout = self.layout
        layout.operator(wdr_importer.IMPORT_OT_wdr_reader.bl_idname, text="Model (.wdr)")
        layout.operator(wdd_importer.IMPORT_OT_wdd_importer.bl_idname, text="Models (.wdd)")
        layout.operator(archive_importer.IMPORT_OT_wft_reader.bl_idname, text="Vehicle (.wft)")
        layout.operator(archive_importer.IMPORT_OT_img_models.bl_idname, text="Models from Archive (.img)")
        layout.operator(texture_importer.IMPORT_OT_wtd_textures.bl_idname, text="Textures (.wtd / .img)")
        layout.separator()
        layout.operator(map_importer.IMPORT_OT_wpl_placements.bl_idname, text="Map Placements (.wpl)")
        layout.operator(map_importer.IMPORT_OT_ide_definitions.bl_idname, text="Item Definitions (.ide)")
        layout.operator(map_importer.IMPORT_OT_ipl_effects.bl_idname, text="Effects (.ipl)")
        layout.separator()
        layout.operator(import_iv_mesh_odr.ImportOpenIVFormats.bl_idname, text="OpenFormats Model (.odr / .mesh)")


class BLENDR_MT_import_rdr2(Menu):
    bl_idname = "BLENDR_MT_import_rdr2"
    bl_label = "Red Dead Redemption 2"

    def draw(self, context):
        layout = self.layout
        layout.operator(rdr2_model_importer.IMPORT_OT_rdr2_native.bl_idname, text="Model (.ydr / .ydd / .yft)")
        layout.operator(rdr2_texture_importer.IMPORT_OT_rdr2_ytd.bl_idname, text="Textures (.ytd)")
        layout.operator(rdr2_archive_importer.IMPORT_OT_rdr2_archive.bl_idname, text="Models and Textures from Archive (.rpf)")
        layout.operator(rdr2_archive_importer.IMPORT_OT_rdr2_archive_info.bl_idname, text="Inspect Archive (.rpf)")
        layout.separator()
        layout.operator(rdr2_xml_importer.IMPORT_OT_rdr2_drawable_xml.bl_idname, text="Model XML (.ydr.xml / .ydd.xml)")
        layout.operator(ymap_importer.IMPORT_OT_rdr2_ymap_xml.bl_idname, text="Map XML (.ymap.xml)")


class BLENDR_MT_import_vi(Menu):
    bl_idname = "BLENDR_MT_import_vi"
    bl_label = "GTA VI"

    def draw(self, context):
        layout = self.layout
        layout.operator(zdr_importer.IMPORT_OT_zdr_reader.bl_idname, text="Model (.zdr)")
        layout.operator(zdr_importer.IMPORT_OT_idr_reader.bl_idname, text="Model (.idr)")
        layout.operator(zdr_importer.IMPORT_OT_hashdr_reader.bl_idname, text="Model (.#dr)")
        layout.operator(zdr_importer.IMPORT_OT_rpf9_drawables.bl_idname, text="Models from Archive (.rpf)")


class BLENDR_MT_import(Menu):
    bl_idname = "BLENDR_MT_import"
    bl_label = "BlenDR"

    def draw(self, context):
        self.layout.menu(BLENDR_MT_import_iv.bl_idname)
        self.layout.menu(BLENDR_MT_import_rdr2.bl_idname)
        self.layout.menu(BLENDR_MT_import_vi.bl_idname)


class BLENDR_MT_export(Menu):
    bl_idname = "BLENDR_MT_export"
    bl_label = "BlenDR"

    def draw(self, context):
        self.layout.operator(export_iv_mesh_odr.ExportODR.bl_idname, text="GTA IV OpenFormats Model (.odr)")
        self.layout.operator(wdr_exporter.EXPORT_OT_wdr.bl_idname, text="GTA IV Model (.wdr)")


classes = (
    BLENDR_MT_import_iv,
    BLENDR_MT_import_rdr2,
    BLENDR_MT_import_vi,
    BLENDR_MT_import,
    BLENDR_MT_export,
)


def draw_import_menu(self, context):
    self.layout.menu(BLENDR_MT_import.bl_idname, text="BlenDR")


def draw_export_menu(self, context):
    self.layout.menu(BLENDR_MT_export.bl_idname, text="BlenDR")


def register():
    wdr_importer.register()
    wdd_importer.register()
    archive_importer.register()
    map_importer.register()
    texture_importer.register()
    zdr_importer.register()
    import_iv_mesh_odr.register()
    export_iv_mesh_odr.register()
    wdr_exporter.register()
    panels.register()
    rdr2_archive_importer.register()
    rdr2_model_importer.register()
    rdr2_xml_importer.register()
    rdr2_texture_importer.register()
    ymap_importer.register()

    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.TOPBAR_MT_file_import.append(draw_import_menu)
    bpy.types.TOPBAR_MT_file_export.append(draw_export_menu)


def unregister():
    bpy.types.TOPBAR_MT_file_export.remove(draw_export_menu)
    bpy.types.TOPBAR_MT_file_import.remove(draw_import_menu)

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)

    ymap_importer.unregister()
    rdr2_texture_importer.unregister()
    rdr2_xml_importer.unregister()
    rdr2_model_importer.unregister()
    rdr2_archive_importer.unregister()
    panels.unregister()
    wdr_exporter.unregister()
    export_iv_mesh_odr.unregister()
    import_iv_mesh_odr.unregister()
    zdr_importer.unregister()
    texture_importer.unregister()
    map_importer.unregister()
    archive_importer.unregister()
    wdd_importer.unregister()
    wdr_importer.unregister()
