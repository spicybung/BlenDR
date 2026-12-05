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


def mesh_attribute_domain(domain):
    return {'VERTEX': 'POINT', 'POLYGON': 'FACE'}.get(domain, domain)


def native_mesh_attribute_domain(domain, version):
    if version < (2, 92, 0) and domain == 'POINT':
        return 'VERTEX'
    if version < (2, 93, 0) and domain == 'FACE':
        return 'POLYGON'
    return domain


def create_color_layer(mesh, name, domain='CORNER'):
    """Create an editable color layer; legacy Blender only supports corners."""
    if hasattr(mesh, 'color_attributes'):
        return mesh.color_attributes.new(name=name, type='FLOAT_COLOR', domain=domain)
    if domain != 'CORNER':
        raise ValueError('This Blender version only supports corner color layers.')
    return mesh.vertex_colors.new(name=name)


def set_vertex_normals(mesh, normals):
    normals = list(normals)
    if len(normals) != len(mesh.vertices):
        raise ValueError('The normal count does not match the vertex count.')
    if hasattr(mesh, 'use_auto_smooth'):
        mesh.use_auto_smooth = True
    mesh.normals_split_custom_set_from_vertices(normals)


def write_scalar_attribute(mesh, name, data_type, domain, values):
    values = list(values)
    counts = {'POINT': len(mesh.vertices), 'FACE': len(mesh.polygons), 'CORNER': len(mesh.loops)}
    if domain not in counts or len(values) != counts[domain]:
        raise ValueError('Attribute %s has an unexpected domain or size.' % name)
    if data_type not in ('INT', 'FLOAT'):
        raise ValueError('Attribute %s has an unsupported type.' % name)
    # Use Blender's mesh attributes when they are available.
    attributes = getattr(mesh, 'attributes', None)
    if attributes is not None:
        import bpy
        attribute = attributes.get(name)
        if attribute is None:
            native_domain = native_mesh_attribute_domain(domain, bpy.app.version)
            try:
                attribute = attributes.new(name=name, type=data_type, domain=native_domain)
            except (AttributeError, TypeError, ValueError, RuntimeError):
                attribute = None
        elif mesh_attribute_domain(attribute.domain) != domain or attribute.data_type != data_type:
            raise ValueError('Attribute %s has an incompatible type or domain.' % name)
        if attribute is not None:
            if len(attribute.data) != len(values):
                raise ValueError('Attribute %s has an unexpected size.' % name)
            if hasattr(attribute.data, 'foreach_set'):
                attribute.data.foreach_set('value', values)
            else:
                for item, value in zip(attribute.data, values):
                    item.value = value
            return
    # Older Blender versions keep vertex and polygon values in their own layers.
    if domain in ('POINT', 'FACE'):
        prefix = 'vertex' if domain == 'POINT' else 'polygon'
        suffix = 'int' if data_type == 'INT' else 'float'
        collection = getattr(mesh, prefix + '_layers_' + suffix, None)
        if collection is not None:
            attribute = collection.get(name) or collection.new(name=name)
            for item, value in zip(attribute.data, values):
                item.value = value
            return
    # Blender 2.90 has no general CORNER attributes. Keep exact values as
    # mesh properties, rather than rewriting BMesh topology or losing data.
    mesh['blendr_legacy_' + domain.lower() + '_' + name] = values


def write_int_attribute(mesh, name, domain, values):
    write_scalar_attribute(mesh, name, 'INT', domain, values)


def iter_point_attribute_values(mesh, vertex_index):
    seen = set()
    attributes = getattr(mesh, 'attributes', None)
    if attributes is not None:
        for attribute in attributes:
            if mesh_attribute_domain(attribute.domain) == 'POINT' and attribute.name.startswith('blendr_') and attribute.data_type in {'FLOAT', 'INT', 'BOOLEAN'}:
                seen.add(attribute.name)
                yield attribute.name, attribute.data[vertex_index].value
    for collection_name in ('vertex_layers_float', 'vertex_layers_int'):
        for attribute in getattr(mesh, collection_name, ()):
            if attribute.name.startswith('blendr_') and attribute.name not in seen:
                seen.add(attribute.name)
                yield attribute.name, attribute.data[vertex_index].value
    for key in mesh.keys():
        prefix = 'blendr_legacy_point_'
        if key.startswith(prefix) and key[len(prefix):] not in seen:
            values = mesh[key]
            if len(values) == len(mesh.vertices):
                yield key[len(prefix):], values[vertex_index]


def mesh_topology(mesh):
    return (
        tuple(tuple(vertex.co) for vertex in mesh.vertices),
        tuple(tuple(edge.vertices) for edge in mesh.edges),
        tuple(tuple(polygon.vertices) for polygon in mesh.polygons),
        tuple((polygon.loop_start, polygon.loop_total) for polygon in mesh.polygons),
        tuple(loop.vertex_index for loop in mesh.loops),
    )


def mesh_corner_data(mesh):
    uv_layers = tuple((layer.name, tuple(tuple(item.uv) for item in layer.data))
                      for layer in mesh.uv_layers)
    colors = mesh.color_attributes if hasattr(mesh, 'color_attributes') else mesh.vertex_colors
    color_layers = tuple((layer.name, getattr(layer, 'domain', 'CORNER'),
                          tuple(tuple(item.color) for item in layer.data)) for layer in colors)
    return uv_layers, color_layers


def write_legacy_int_attributes(mesh, definitions):
    """Create native legacy integer layers after checking topology stability.

    Call before setting split normals: a BMesh round trip can rebuild normals.
    The temporary mesh and order checks prevent changed topology from being
    written back to the original mesh.
    """
    import bmesh
    import bpy

    definitions = list(definitions)
    lengths = {'POINT': len(mesh.vertices), 'FACE': len(mesh.polygons), 'CORNER': len(mesh.loops)}
    for name, domain, values in definitions:
        if domain not in lengths or len(values) != lengths[domain]:
            raise ValueError('Attribute %s has an unexpected domain or size.' % name)
    expected = mesh_topology(mesh)
    expected_corner_data = mesh_corner_data(mesh)
    bm = bmesh.new()
    check = None
    try:
        bm.from_mesh(mesh)
        bm.verts.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        bm.verts.index_update()
        bm.faces.index_update()
        if len(bm.verts) != len(mesh.vertices) or len(bm.faces) != len(mesh.polygons):
            raise ValueError('BMesh cannot retain this mesh topology.')
        for polygon, face in zip(mesh.polygons, bm.faces):
            original = tuple(mesh.loops[index].vertex_index for index in polygon.loop_indices)
            converted = tuple(loop.vert.index for loop in face.loops)
            if original != converted:
                raise ValueError('BMesh cannot retain this mesh face or corner order.')
        # Keep the original corner order when writing the integer layers.
        for name, domain, values in definitions:
            sequence = {'POINT': bm.verts, 'FACE': bm.faces, 'CORNER': bm.loops}[domain]
            layer = sequence.layers.int.get(name) or sequence.layers.int.new(name)
            if domain == 'POINT':
                for vertex, value in zip(bm.verts, values):
                    vertex[layer] = int(value)
            elif domain == 'FACE':
                for face, value in zip(bm.faces, values):
                    face[layer] = int(value)
            else:
                for polygon, face in zip(mesh.polygons, bm.faces):
                    for loop_index, loop in zip(polygon.loop_indices, face.loops):
                        loop[layer] = int(values[loop_index])
        # Check positions, faces, UVs and colors before changing the original mesh.
        check = mesh.copy()
        bm.to_mesh(check)
        check.update()
        if mesh_topology(check) != expected:
            raise ValueError('BMesh cannot retain this mesh topology.')
        if mesh_corner_data(check) != expected_corner_data:
            raise ValueError('BMesh cannot retain this mesh UV and color data.')
        bm.to_mesh(mesh)
        mesh.update()
    finally:
        if check is not None:
            bpy.data.meshes.remove(check)
        bm.free()


def write_int_attributes(mesh, definitions):
    definitions = [(name, domain, list(values)) for name, domain, values in definitions]
    lengths = {'POINT': len(mesh.vertices), 'FACE': len(mesh.polygons), 'CORNER': len(mesh.loops)}
    for name, domain, values in definitions:
        if domain not in lengths or len(values) != lengths[domain]:
            raise ValueError('Attribute %s has an unexpected domain or size.' % name)
    if hasattr(mesh, 'attributes'):
        for name, domain, values in definitions:
            write_int_attribute(mesh, name, domain, values)
        return
    try:
        write_legacy_int_attributes(mesh, definitions)
        mesh['blendr_legacy_corner_storage'] = 'bmesh_int_layers'
    except ValueError:
        # Some Blender meshes cannot be represented by BMesh without changing
        # topology. Preserve their corner data as mesh properties instead.
        for name, domain, values in definitions:
            write_int_attribute(mesh, name, domain, values)
        mesh['blendr_legacy_corner_storage'] = 'mesh_properties'
