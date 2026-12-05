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

from pathlib import Path

from .img import read_img, read_img_entry
from .wtd import read_wtd, read_wtd_bytes


#######################################################
def read_texture_files(filepaths, name_filter='', max_textures=0, wanted_names=None):
    if max_textures < 0:
        raise ValueError("The texture limit cannot be negative.")
    filepaths = [Path(path) for path in filepaths]
    wanted = None if wanted_names is None else {name.casefold() for name in wanted_names}
    needle = name_filter.casefold()
    textures = []
    errors = []
    warnings = []
    dictionary_count = 0
    limit_reached = False

    def add_dictionary(dictionary, source, archive_offset=None):
        nonlocal dictionary_count, limit_reached
        dictionary_count += 1
        warnings.extend(dictionary.get('warnings', []))
        for error in dictionary.get('errors', []):
            entry = {'source': str(source), **error}
            if archive_offset is not None:
                entry['offset'] = archive_offset
            errors.append(entry)
        for original in dictionary['textures']:
            name = original['name'].casefold()
            if needle and needle not in name:
                continue
            if wanted is not None and name not in wanted:
                continue
            texture = dict(original)
            texture['source_path'] = str(source)
            if archive_offset is not None:
                texture['archive_offset'] = archive_offset
            textures.append(texture)
            if max_textures and len(textures) >= max_textures:
                limit_reached = True
                return

    for path in filepaths:
        path = Path(path)
        if path.suffix.lower() == '.img':
            try:
                archive = read_img(path)
            except (OSError, ValueError) as error:
                errors.append({'source': str(path), 'error': str(error)})
                continue
            warnings.extend(archive['warnings'])
            errors.extend({'source': str(path), **entry} for entry in archive['errors'])
            for entry in archive['entries']:
                if entry['version'] != 8:
                    continue
                try:
                    dictionary = read_wtd_bytes(read_img_entry(archive, entry), name=entry['name'],
                                                allow_partial=True)
                    add_dictionary(dictionary, path, entry['offset'])
                except (OSError, ValueError) as error:
                    errors.append({'source': str(path), 'offset': entry['offset'], 'error': str(error)})
                if limit_reached:
                    break
        else:
            try:
                add_dictionary(read_wtd(path, allow_partial=True), path)
            except (OSError, ValueError) as error:
                errors.append({'source': str(path), 'error': str(error)})
        if limit_reached:
            break
    return textures, {
        'sources': [str(path) for path in filepaths],
        'dictionary_count': dictionary_count,
        'texture_count': len(textures),
        'limit_reached': limit_reached,
        'errors': errors,
        'warnings': warnings,
    }
