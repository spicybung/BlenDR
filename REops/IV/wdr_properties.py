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
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import PropertyGroup


GENERAL_SHADERS = (
    ('gta_default.sps', 'Default', 'gta_default.sps', 'NONE', 0),
    ('gta_alpha.sps', 'Alpha', 'gta_alpha.sps', 'NONE', 1),
    ('gta_decal.sps', 'Decal', 'gta_decal.sps', 'NONE', 2),
    ('gta_decal_glue.sps', 'Decal Glue', 'gta_decal_glue.sps', 'NONE', 3),
    ('gta_decal_dirt.sps', 'Decal Dirt', 'gta_decal_dirt.sps', 'NONE', 4),
    ('gta_decal_amb_only.sps', 'Decal Amb Only', 'gta_decal_amb_only.sps', 'NONE', 5),
    ('gta_decal_normal_only.sps', 'Decal Normal Only', 'gta_decal_normal_only.sps', 'NONE', 6),
    ('gta_cutout.sps', 'Cutout', 'gta_cutout.sps', 'NONE', 7),
    ('gta_cutout_fence.sps', 'Cutout Fence', 'gta_cutout_fence.sps', 'NONE', 8),
    ('gta_normal.sps', 'Normal', 'gta_normal.sps', 'NONE', 9),
    ('gta_normal_alpha.sps', 'Normal Alpha', 'gta_normal_alpha.sps', 'NONE', 10),
    ('gta_normal_cutout.sps', 'Normal Cutout', 'gta_normal_cutout.sps', 'NONE', 11),
    ('gta_normal_spec.sps', 'Normal Spec', 'gta_normal_spec.sps', 'NONE', 12),
    ('gta_normal_spec_alpha.sps', 'Normal Spec Alpha', 'gta_normal_spec_alpha.sps', 'NONE', 13),
    ('gta_normal_spec_reflect.sps', 'Normal Spec Reflect', 'gta_normal_spec_reflect.sps', 'NONE', 14),
    ('gta_normal_spec_reflect_alpha.sps', 'Normal Spec Reflect Alpha', 'gta_normal_spec_reflect_alpha.sps', 'NONE', 15),
    ('gta_normal_spec_reflect_emissive.sps', 'Normal Spec Reflect Emissive', 'gta_normal_spec_reflect_emissive.sps', 'NONE', 16),
    ('gta_normal_spec_reflect_emissive_alpha.sps', 'Normal Spec Reflect Emissive Alpha', 'gta_normal_spec_reflect_emissive_alpha.sps', 'NONE', 17),
    ('gta_normal_spec_reflect_emissivenight.sps', 'Normal Spec Reflect Emissivenight', 'gta_normal_spec_reflect_emissivenight.sps', 'NONE', 18),
    ('gta_normal_spec_reflect_emissivenight_alpha.sps', 'Normal Spec Reflect Emissivenight Alpha', 'gta_normal_spec_reflect_emissivenight_alpha.sps', 'NONE', 19),
    ('gta_normal_spec_cubemap_reflect.sps', 'Normal Spec Cubemap Reflect', 'gta_normal_spec_cubemap_reflect.sps', 'NONE', 20),
    ('gta_normal_reflect.sps', 'Normal Reflect', 'gta_normal_reflect.sps', 'NONE', 21),
    ('gta_normal_reflect_alpha.sps', 'Normal Reflect Alpha', 'gta_normal_reflect_alpha.sps', 'NONE', 22),
    ('gta_normal_reflect_decal.sps', 'Normal Reflect Decal', 'gta_normal_reflect_decal.sps', 'NONE', 23),
    ('gta_normal_cubemap_reflect.sps', 'Normal Cubemap Reflect', 'gta_normal_cubemap_reflect.sps', 'NONE', 24),
    ('gta_normal_decal.sps', 'Normal Decal', 'gta_normal_decal.sps', 'NONE', 25),
    ('gta_normal_spec_decal.sps', 'Normal Spec Decal', 'gta_normal_spec_decal.sps', 'NONE', 26),
    ('gta_normal_spec_reflect_decal.sps', 'Normal Spec Reflect Decal', 'gta_normal_spec_reflect_decal.sps', 'NONE', 27),
    ('gta_spec.sps', 'Spec', 'gta_spec.sps', 'NONE', 28),
    ('gta_spec_alpha.sps', 'Spec Alpha', 'gta_spec_alpha.sps', 'NONE', 29),
    ('gta_spec_const.sps', 'Spec Const', 'gta_spec_const.sps', 'NONE', 30),
    ('gta_spec_decal.sps', 'Spec Decal', 'gta_spec_decal.sps', 'NONE', 31),
    ('gta_spec_reflect.sps', 'Spec Reflect', 'gta_spec_reflect.sps', 'NONE', 32),
    ('gta_spec_reflect_alpha.sps', 'Spec Reflect Alpha', 'gta_spec_reflect_alpha.sps', 'NONE', 33),
    ('gta_spec_reflect_decal.sps', 'Spec Reflect Decal', 'gta_spec_reflect_decal.sps', 'NONE', 34),
    ('gta_reflect.sps', 'Reflect', 'gta_reflect.sps', 'NONE', 35),
    ('gta_reflect_alpha.sps', 'Reflect Alpha', 'gta_reflect_alpha.sps', 'NONE', 36),
    ('gta_reflect_decal.sps', 'Reflect Decal', 'gta_reflect_decal.sps', 'NONE', 37),
    ('gta_cubemap_reflect.sps', 'Cubemap Reflect', 'gta_cubemap_reflect.sps', 'NONE', 38),
    ('gta_glass.sps', 'Glass', 'gta_glass.sps', 'NONE', 39),
    ('gta_glass_spec.sps', 'Glass Spec', 'gta_glass_spec.sps', 'NONE', 40),
    ('gta_glass_normal_spec_reflect.sps', 'Glass Normal Spec Reflect', 'gta_glass_normal_spec_reflect.sps', 'NONE', 41),
    ('gta_glass_reflect.sps', 'Glass Reflect', 'gta_glass_reflect.sps', 'NONE', 42),
    ('gta_glass_emissive.sps', 'Glass Emissive', 'gta_glass_emissive.sps', 'NONE', 43),
    ('gta_glass_emissive_alpha.sps', 'Glass Emissive Alpha', 'gta_glass_emissive_alpha.sps', 'NONE', 44),
    ('gta_glass_emissivenight.sps', 'Glass Emissivenight', 'gta_glass_emissivenight.sps', 'NONE', 45),
    ('gta_glass_emissivenight_alpha.sps', 'Glass Emissivenight Alpha', 'gta_glass_emissivenight_alpha.sps', 'NONE', 46),
    ('gta_emissive.sps', 'Emissive', 'gta_emissive.sps', 'NONE', 47),
    ('gta_emissive_alpha.sps', 'Emissive Alpha', 'gta_emissive_alpha.sps', 'NONE', 48),
    ('gta_emissivestrong.sps', 'Emissivestrong', 'gta_emissivestrong.sps', 'NONE', 49),
    ('gta_emissivestrong_alpha.sps', 'Emissivestrong Alpha', 'gta_emissivestrong_alpha.sps', 'NONE', 50),
    ('gta_emissivenight.sps', 'Emissivenight', 'gta_emissivenight.sps', 'NONE', 51),
    ('gta_emissivenight_alpha.sps', 'Emissivenight Alpha', 'gta_emissivenight_alpha.sps', 'NONE', 52),
    ('gta_parallax.sps', 'Parallax', 'gta_parallax.sps', 'NONE', 53),
    ('gta_parallax_specmap.sps', 'Parallax Specmap', 'gta_parallax_specmap.sps', 'NONE', 54),
    ('gta_parallax_steep.sps', 'Parallax Steep', 'gta_parallax_steep.sps', 'NONE', 55),
)

PED_SHADERS = (
    ('gta_ped.sps', 'Ped', 'gta_ped.sps', 'NONE', 0),
    ('gta_ped_reflect.sps', 'Ped Reflect', 'gta_ped_reflect.sps', 'NONE', 1),
    ('gta_ped_skin.sps', 'Ped Skin', 'gta_ped_skin.sps', 'NONE', 2),
    ('gta_ped_skin_blendshape.sps', 'Ped Skin Blendshape', 'gta_ped_skin_blendshape.sps', 'NONE', 3),
    ('gta_hair_sorted_alpha.sps', 'Hair Sorted Alpha', 'gta_hair_sorted_alpha.sps', 'NONE', 4),
    ('gta_hair_sorted_alpha_expensive.sps', 'Hair Sorted Alpha Expensive', 'gta_hair_sorted_alpha_expensive.sps', 'NONE', 5),
    ('gta_ped_alpha.sps', 'Ped Alpha', 'gta_ped_alpha.sps', 'NONE', 6),
    ('gta_ped_reflect_alpha.sps', 'Ped Reflect Alpha', 'gta_ped_reflect_alpha.sps', 'NONE', 7),
)

VEHICLE_SHADERS = (
    ('gta_vehicle_badges.sps', 'Vehicle Badges', 'gta_vehicle_badges.sps', 'NONE', 0),
    ('gta_vehicle_chrome.sps', 'Vehicle Chrome', 'gta_vehicle_chrome.sps', 'NONE', 1),
    ('gta_vehicle_generic.sps', 'Vehicle Generic', 'gta_vehicle_generic.sps', 'NONE', 2),
    ('gta_vehicle_interior.sps', 'Vehicle Interior', 'gta_vehicle_interior.sps', 'NONE', 3),
    ('gta_vehicle_interior2.sps', 'Vehicle Interior2', 'gta_vehicle_interior2.sps', 'NONE', 4),
    ('gta_vehicle_lightsemissive.sps', 'Vehicle Lightsemissive', 'gta_vehicle_lightsemissive.sps', 'NONE', 5),
    ('gta_vehicle_mesh.sps', 'Vehicle Mesh', 'gta_vehicle_mesh.sps', 'NONE', 6),
    ('gta_vehicle_paint1.sps', 'Vehicle Paint1', 'gta_vehicle_paint1.sps', 'NONE', 7),
    ('gta_vehicle_paint2.sps', 'Vehicle Paint2', 'gta_vehicle_paint2.sps', 'NONE', 8),
    ('gta_vehicle_paint3.sps', 'Vehicle Paint3', 'gta_vehicle_paint3.sps', 'NONE', 9),
    ('gta_vehicle_rims2.sps', 'Vehicle Rims2', 'gta_vehicle_rims2.sps', 'NONE', 11),
    ('gta_vehicle_rubber.sps', 'Vehicle Rubber', 'gta_vehicle_rubber.sps', 'NONE', 12),
    ('gta_vehicle_shuts.sps', 'Vehicle Shuts', 'gta_vehicle_shuts.sps', 'NONE', 13),
    ('gta_vehicle_tire.sps', 'Vehicle Tire', 'gta_vehicle_tire.sps', 'NONE', 14),
    ('gta_vehicle_vehglass.sps', 'Vehicle Vehglass', 'gta_vehicle_vehglass.sps', 'NONE', 15),
    ('gta_vehicle_lights.sps', 'Vehicle Lights', 'gta_vehicle_lights.sps', 'NONE', 16),
    ('gta_vehicle_nosplash.sps', 'Vehicle Nosplash', 'gta_vehicle_nosplash.sps', 'NONE', 17),
    ('gta_vehicle_nowater.sps', 'Vehicle Nowater', 'gta_vehicle_nowater.sps', 'NONE', 18),
)

OTHER_SHADERS = (
    ('gta_mirror.sps', 'Mirror', 'gta_mirror.sps', 'NONE', 0),
    ('gta_trees.sps', 'Trees', 'gta_trees.sps', 'NONE', 1),
    ('gta_wire.sps', 'Wire', 'gta_wire.sps', 'NONE', 2),
    ('gta_diffuse_instance.sps', 'Diffuse Instance', 'gta_diffuse_instance.sps', 'NONE', 3),
    ('gta_radar.sps', 'Radar', 'gta_radar.sps', 'NONE', 4),
    ('gta_rmptfx_mesh.sps', 'Rmptfx Mesh', 'gta_rmptfx_mesh.sps', 'NONE', 5),
    ('null.sps', 'Null', 'null.sps', 'NONE', 6),
    ('gta_grass.sps', 'Grass', 'gta_grass.sps', 'NONE', 7),
    ('gta_terrain_va_2lyr.sps', 'Terrain Va 2Lyr', 'gta_terrain_va_2lyr.sps', 'NONE', 8),
    ('gta_terrain_va_3lyr.sps', 'Terrain Va 3Lyr', 'gta_terrain_va_3lyr.sps', 'NONE', 9),
    ('gta_terrain_va_4lyr.sps', 'Terrain Va 4Lyr', 'gta_terrain_va_4lyr.sps', 'NONE', 10),
)

CUSTOM_SHADERS = (
    ('gta_custom.sps', 'Custom', 'gta_custom.sps', 'NONE', 0),
)


CATEGORIES = (
    ('general', 'General', 'General shaders'),
    ('ped', 'Ped', 'Ped shaders'),
    ('vehicle', 'Vehicle', 'Vehicle shaders'),
    ('other', 'Other', 'Other shaders'),
)


#######################################################
# Keep the saved IV material settings available to the shader panel.
#######################################################
class BlenDRDrawableMaterialProperties(PropertyGroup):
    source_material: StringProperty(name='Source Material', description='Imported IV material to use for shader settings')
    shader_category: EnumProperty(items=CATEGORIES, default='general', name='Category')
    shaders_general: EnumProperty(items=GENERAL_SHADERS, default='gta_default.sps', name='Shader')
    shaders_ped: EnumProperty(items=PED_SHADERS, default='gta_ped.sps', name='Shader')
    shaders_vehicle: EnumProperty(items=VEHICLE_SHADERS, default='gta_vehicle_badges.sps', name='Shader')
    shaders_other: EnumProperty(items=OTHER_SHADERS, default='gta_mirror.sps', name='Shader')
    shaders_custom: EnumProperty(items=CUSTOM_SHADERS, default='gta_custom.sps', name='Shader')
    embed_diffuse_texture: BoolProperty(name='Embed diffuse texture', default=False)
    embed_specular_texture: BoolProperty(name='Embed specular texture', default=False)
    embed_bump_texture: BoolProperty(name='Embed normal texture', default=False)
    embed_environment_texture: BoolProperty(name='Embed environment texture', default=False)
    diffuse_texture_name: StringProperty(name='Diffuse texture')
    specular_texture_name: StringProperty(name='Specular texture')
    bump_texture_name: StringProperty(name='Normal texture')
    environment_texture_name: StringProperty(name='Environment texture')
    specular_factor: FloatProperty(name='Specular factor', min=0.001, max=200.0)
    specular_color_factor: FloatProperty(name='Specular color factor', min=0.001, max=2.0)
    spec_map_int_mask: FloatVectorProperty(name='Specular mask', subtype='COLOR', size=3, default=(1.0, 0.0, 0.0), min=0.0, max=1.0)
    bumpiness: FloatProperty(name='Bumpiness', min=0.001, max=2.0)
    reflective_power: FloatProperty(name='Reflective power', min=0.001, max=2.0)
    z_shift: FloatProperty(name='Z shift', min=0.001, max=2.0)
    emissive_multiplier: FloatProperty(name='Emissive multiplier', min=0.001, max=200.0)
    parallax_scale_bias: FloatProperty(name='Parallax scale bias', min=0.001, max=2.0)
    dirt_decal_mask: FloatVectorProperty(name='Dirt decal mask', subtype='COLOR', size=4, default=(0.0, 0.0, 0.0, 0.0), min=0.0, max=1.0)
    sub_color: FloatVectorProperty(name='Sub color', subtype='COLOR', size=4, default=(0.2, 0.0825, 0.025, 1.0), min=0.0, max=1.0)
    order_number: IntProperty(name='Order number', default=1, min=1, max=5)
    world_instance_matrix: FloatVectorProperty(name='World instance matrix', size=4, default=(0.0, 0.0, 0.0, 0.0), min=-2.0, max=2.0)
    world_instance_inverse_transpose: FloatVectorProperty(name='World instance inverse transpose', size=4, default=(0.0, 0.0, 0.0, 0.0), min=-2.0, max=2.0)
    fade_thickness: FloatProperty(name='Fade thickness', min=0.001, max=2.0)


#######################################################
class BlenDRSkelDataProperties(PropertyGroup):
    id: IntProperty(name='ID', default=-1)
    index: IntProperty(name='Index', default=-1)
    mirror: IntProperty(name='Mirror', default=-1)


#######################################################
class BlenDRSkelArmatureBoneDataProperties(PropertyGroup):
    id: IntProperty(name='Bone ID', default=-1, min=-1, max=65535,
                    description='Use -1 for the imported or automatic ID')
    index: IntProperty(name='Bone Number', default=-1, min=-1, max=255,
                       description='Use -1 for the imported or automatic bone number')
    mirror: IntProperty(name='Mirror Bone Number', default=-1, min=-1, max=255,
                        description='Use -1 for the imported value or this bone')


# Retain bone flags stored by previous BlenDR versions.
for flag in ('invisible', 'lock_rotation_xyz', 'lock_rotation_x', 'lock_rotation_y', 'lock_rotation_z',
             'limit_rotation_x', 'limit_rotation_y', 'limit_rotation_z', 'lock_translation_x',
             'lock_translation_y', 'lock_translation_z', 'limit_translation_x', 'limit_translation_y',
             'limit_translation_z', 'lock_scale_x', 'lock_scale_y', 'lock_scale_z',
             'limit_scale_x', 'limit_scale_y', 'limit_scale_z'):
    key = 'flag_' + flag
    label = flag.replace('_', ' ').capitalize()
    BlenDRSkelDataProperties.__annotations__[key] = BoolProperty(name=label, default=(flag == 'invisible'))
    default = flag in ('invisible', 'lock_rotation_xyz', 'lock_rotation_x', 'lock_rotation_y', 'lock_rotation_z')
    BlenDRSkelArmatureBoneDataProperties.__annotations__[key] = BoolProperty(name=label, default=default)


ROTATIONS = tuple((value, 'Do not override' if value == 'dont_override' else value, '')
                  for value in ('dont_override', 'XYZ', 'XZY', 'YXZ', 'YZX', 'ZXY', 'ZYX'))


#######################################################
class BlenDRSkelCollectionProperties(PropertyGroup):
    override_rotation_mode: EnumProperty(items=ROTATIONS, default='dont_override', name='Rotation')
    force_lock_location_armature: BoolProperty(name='Lock root location', default=True)
    flag_have_bone_world_orientation: BoolProperty(name='Bone world orientation', default=True)
    flag_have_bone_mappings: BoolProperty(name='Bone mappings', default=True)
    flag_authored_orientation: BoolProperty(name='Authored orientation', default=True)
    flag_unk0: BoolProperty(name='Unknown flag', default=False)


property_classes = (BlenDRDrawableMaterialProperties, BlenDRSkelDataProperties,
                    BlenDRSkelCollectionProperties, BlenDRSkelArmatureBoneDataProperties)


#######################################################
def register():
    for cls in property_classes:
        bpy.utils.register_class(cls)
    bpy.types.Material.blendr_wdr_drawable = PointerProperty(type=BlenDRDrawableMaterialProperties)
    bpy.types.Object.blendr_wdr_bone = PointerProperty(type=BlenDRSkelDataProperties)
    bpy.types.Collection.blendr_wdr_skel = PointerProperty(type=BlenDRSkelCollectionProperties)
    bpy.types.Bone.blendr_wdr_bone = PointerProperty(type=BlenDRSkelArmatureBoneDataProperties)


#######################################################
def unregister():
    for owner, name in ((bpy.types.Material, 'blendr_wdr_drawable'),
                        (bpy.types.Object, 'blendr_wdr_bone'),
                        (bpy.types.Collection, 'blendr_wdr_skel'),
                        (bpy.types.Bone, 'blendr_wdr_bone')):
        delattr(owner, name)
    for cls in reversed(property_classes):
        bpy.utils.unregister_class(cls)
