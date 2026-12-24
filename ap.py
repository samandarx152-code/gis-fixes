# -*- coding: utf-8 -*-
import io
import os
import zipfile
import tempfile
import streamlit as st
import pandas as pd
import geopandas as gpd
from shapely.validation import make_valid
import folium
from streamlit_folium import st_folium

st.set_page_config(page_title="GIS File Fixer & Converter", layout="wide")
st.title("GIS File Fixer & Converter (MVP)")
st.caption("KML, GeoJSON, CSV/Excel va ZIP (Shapefile) fayllarni tozalash va EPSG:4326 formatiga o'tkazish")

def load_gis_file(uploaded_file):
   suffix = os.path.splitext(uploaded_file.name)[1].lower()
   with tempfile.TemporaryDirectory() as tmpdir:
       input_path = os.path.join(tmpdir, uploaded_file.name)
       with open(input_path, "wb") as f:
           f.write(uploaded_file.getbuffer())

       if suffix == ".zip":
           with zipfile.ZipFile(input_path, "r") as zf:
               zf.extractall(tmpdir)
           shp_files = []
           for root, _, files in os.walk(tmpdir):
               for file in files:
                   if file.lower().endswith(".shp"):
                       shp_files.append(os.path.join(root, file))
           if not shp_files:
               raise ValueError("ZIP ichida .shp fayl topilmadi.")
           gdf = gpd.read_file(shp_files[0])
           return gdf

       elif suffix in [".csv", ".xlsx"]:
           df = pd.read_csv(input_path) if suffix == ".csv" else pd.read_excel(input_path)
           lat_col = next((c for c in df.columns if c.lower() in ["lat", "latitude", "y"]), None)
           lon_col = next((c for c in df.columns if c.lower() in ["lon", "lng", "longitude", "x"]), None)
           if not lat_col or not lon_col:
               raise ValueError("Jadvalda lat/lon yoki x/y ustunlari topilmadi.")
           df = df.dropna(subset=[lat_col, lon_col])
           gdf = gpd.GeoDataFrame(
               df,
               geometry=gpd.points_from_xy(df[lon_col], df[lat_col]),
               crs="EPSG:4326"
           )
           return gdf

       else:
           return gpd.read_file(input_path)

def fix_geometries(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
   gdf = gdf.copy()
   gdf = gdf[gdf.geometry.notnull() & ~gdf.geometry.is_empty]

   fixed_geoms = []
   for geom in gdf.geometry:
       if not geom.is_valid:
           geom = make_valid(geom)
       fixed_geoms.append(geom)
   gdf["geometry"] = fixed_geoms

   for col in gdf.select_dtypes(include="object").columns:
       if col != "geometry":
           gdf[col] = gdf[col].fillna("").astype(str).str.strip()
   return gdf

def export_gdf(gdf: gpd.GeoDataFrame, out_format: str):
   with tempfile.TemporaryDirectory() as tmpdir:
       if out_format == "GeoJSON":
           out_path = os.path.join(tmpdir, "cleaned.geojson")
           gdf.to_file(out_path, driver="GeoJSON")
           with open(out_path, "rb") as f:
               return f.read(), "cleaned.geojson", "application/geo+json"

       elif out_format == "KML":
           out_path = os.path.join(tmpdir, "cleaned.kml")
           gdf.to_file(out_path, driver="KML")
           with open(out_path, "rb") as f:
               return f.read(), "cleaned.kml", "application/vnd.google-earth.kml+xml"

       elif out_format == "Shapefile (.zip)":
           shp_dir = os.path.join(tmpdir, "shp_out")
           os.makedirs(shp_dir, exist_ok=True)
           shp_path = os.path.join(shp_dir, "cleaned.shp")
           gdf.to_file(shp_path, driver="ESRI Shapefile", encoding="utf-8")

           zip_buffer = io.BytesIO()
           with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
               for fname in os.listdir(shp_dir):
                   zf.write(os.path.join(shp_dir, fname), arcname=fname)
           return zip_buffer.getvalue(), "cleaned_shapefile.zip", "application/zip"

uploaded = st.file_uploader(
   "Fayl yuklang (.zip [SHP], .geojson, .kml, .csv, .xlsx)",
   type=["zip", "geojson", "json", "kml", "csv", "xlsx"]
)

col1, col2, col3 = st.columns(3)
with col1:
   source_crs = st.text_input("Boshlang'ich CRS (agar bo'sh bo'lsa avtomatik)", value="")
with col2:
   target_crs = st.selectbox("Chiqish CRS", ["EPSG:4326", "EPSG:3857", "EPSG:32642"])
with col3:
   out_format = st.selectbox("Chiqish formati", ["GeoJSON", "Shapefile (.zip)", "KML"])

if uploaded:
   try:
       gdf = load_gis_file(uploaded)

       if gdf.crs is None and source_crs.strip():
           gdf = gdf.set_crs(source_crs.strip())

       gdf = fix_geometries(gdf)

       if gdf.crs is not None:
           gdf = gdf.to_crs(target_crs)
       else:
           st.warning("Faylda CRS aniqlanmadi. Yuqorida boshlang'ich CRS kiriting (masalan: EPSG:4326).")

       st.success(f"Tayyor! Qatorlar soni: {len(gdf)} | CRS: {gdf.crs}")

       preview_gdf = gdf.to_crs("EPSG:4326") if (gdf.crs and str(gdf.crs) != "EPSG:4326") else gdf
       bounds = preview_gdf.total_bounds
       center_lat = (bounds[1] + bounds[3]) / 2
       center_lon = (bounds[0] + bounds[2]) / 2

       m = folium.Map(location=[center_lat, center_lon], zoom_start=10)
       folium.GeoJson(preview_gdf.to_json()).add_to(m)
       st_folium(m, width=900, height=420)

       data_bytes, filename, mime = export_gdf(gdf, out_format)
       st.download_button(
           label=f"Yuklab olish ({filename})",
           data=data_bytes,
           file_name=filename,
           mime=mime
       )

   except Exception as e:
       st.error(f"Xatolik yuz berdi: {e}")