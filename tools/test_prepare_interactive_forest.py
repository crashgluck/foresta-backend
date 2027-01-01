"""Meaningful edge cases for the offline exporter; no application database access."""
import unittest

import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from shapely.geometry import MultiPolygon, Polygon

from prepare_interactive_forest import local_geometry, sample_grid, sample_raster, terrain_coverage, terrain_triangles, surface_mesh
from shapely.strtree import STRtree


class ExportGeometryTests(unittest.TestCase):
    def setUp(self):
        self.grid = {'width': 5, 'height': 5, 'step': 1, 'west': -2, 'north': -2, 'values': [10.] * 25}

    def test_holes_and_multipolygon_parts_are_preserved(self):
        outer = [(-1.8, -1.8), (-.1, -1.8), (-.1, 1.8), (-1.8, 1.8), (-1.8, -1.8)]
        hole = [(-1.5, -.5), (-.5, -.5), (-.5, .5), (-1.5, .5), (-1.5, -.5)]
        first = Polygon(outer, [hole])
        second = Polygon([(.2, -.2), (.8, -.2), (.8, .2), (.2, .2), (.2, -.2)])
        result = local_geometry(MultiPolygon([first, second]), [0, 0, 0], self.grid)
        self.assertEqual(result['type'], 'MultiPolygon')
        self.assertEqual(len(result['coordinates']), 2)
        self.assertEqual(len(result['coordinates'][0]), 2)
        self.assertEqual(result['coordinates'][0][0][0], [-1.8, 10., 1.8])

    def test_nodata_removes_coverage_instead_of_flattening_terrain(self):
        self.grid['values'][12] = None
        self.assertIsNone(sample_grid(self.grid, 0, 0))
        self.assertIsNone(sample_grid(self.grid, -5, 0))
        coverage = terrain_coverage(self.grid, [0, 0, 0])
        self.assertEqual(coverage.area, 12)
        self.assertTrue(len(coverage.interiors))
        crossing = Polygon([(-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5)])
        self.assertIsNone(local_geometry(crossing, [0, 0, 0], self.grid))

    def test_bilinear_raster_uses_centres_and_preserves_missing_samples(self):
        with MemoryFile() as memory:
            with memory.open(driver='GTiff', width=3, height=3, count=1, dtype='float32', nodata=-9999,
                             crs='EPSG:32719', transform=from_origin(0, 3, 1, 1)) as dataset:
                dataset.write(np.array([[1, 2, 3], [4, 5, 6], [7, 8, -9999]], dtype='float32'), 1)
                self.assertAlmostEqual(sample_raster(dataset, 1, 2), 3)
                self.assertIsNone(sample_raster(dataset, 2, 1))
                self.assertIsNone(sample_raster(dataset, -1, 4))

    def test_prepared_surfaces_follow_ground_triangles_and_keep_holes(self):
        self.grid['values'] = [float(i * i % 17) for i in range(25)]
        polygon = Polygon([(-1.8, -1.8), (1.8, -1.8), (1.8, 1.8), (-1.8, 1.8)],
                          [[(-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5)]])
        triangles, heights = terrain_triangles(self.grid, [0, 0, 0])
        positions = surface_mesh(polygon, [0, 0, 0], triangles, heights, STRtree(triangles))
        self.assertTrue(positions)
        area = 0
        for start in range(0, len(positions), 9):
            vertices = [positions[start + i:start + i + 3] for i in (0, 3, 6)]
            for x, y, z in vertices:
                self.assertAlmostEqual(y, sample_grid(self.grid, x, z), delta=.002)
            triangle = Polygon([(v[0], -v[2]) for v in vertices])
            area += triangle.area
            self.assertTrue(polygon.buffer(.002).covers(triangle))
        self.assertAlmostEqual(area, polygon.area, delta=.01)


if __name__ == '__main__':
    unittest.main()
