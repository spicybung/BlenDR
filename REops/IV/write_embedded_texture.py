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

from .wdr_material import read_packed_diffuse
import copy


#######################################################
# Read each texture from the material's current packed image.
#######################################################
def read_embedded_pixels(material, reference):
    if not reference.get('embedded'):
        raise ValueError('The material texture is not embedded.')
    if 'parameter_index' not in reference:
        raise ValueError('The material texture has no parameter index.')
    source = {'texture_parameter_index': reference['parameter_index'],
              'texture_metadata': reference}
    return bytes(read_packed_diffuse(material, source).data)


#######################################################
# Read the current packed images for each embedded shader texture.
#######################################################
def prepare_embedded_images(material, description):
    result = copy.deepcopy(description)
    for reference in result.get('texture_references', []):
        if reference.get('embedded'):
            reference['pixel_data'] = read_embedded_pixels(material, reference)
    return result
