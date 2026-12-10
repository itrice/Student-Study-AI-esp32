# The following lines of boilerplate have to be in your project's
# CMakeLists in this exact order for cmake to work correctly
cmake_minimum_required(VERSION 3.16)

# Add this line to disable the specific warning
add_compile_options(-Wno-missing-field-initializers)

include($ENV{IDF_PATH}/tools/cmake/project.cmake)
# "Trim" the build. Include the minimal set of components, main, and anything it depends on.
idf_build_set_property(MINIMAL_BUILD ON)

# The repository default; scripts/build.py can stamp a per-build version through
# XIAOZHI_PROJECT_VER so the app descriptor (OTA hello, serial log, firmware
# filename) identifies exactly which build the board is running.
set(XIAOZHI_DEFAULT_PROJECT_VER "2.6.0")
if(DEFINED ENV{XIAOZHI_PROJECT_VER} AND NOT "$ENV{XIAOZHI_PROJECT_VER}" STREQUAL "")
    set(PROJECT_VER "$ENV{XIAOZHI_PROJECT_VER}")
else()
    set(PROJECT_VER "${XIAOZHI_DEFAULT_PROJECT_VER}")
endif()
project(xiaozhi)
