# C++ benchmark programs, one executable per *.cc, built by scripts/build_version.sh against the libmata of one revision
# (CMAKE_PREFIX_PATH), with the same flags as the .emp interpreter.
cmake_minimum_required(VERSION 3.20)
project(cc-programs CXX)

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_library(
	LIBMATA mata REQUIRED NO_DEFAULT_PATH
	PATHS ${CMAKE_PREFIX_PATH}
	PATH_SUFFIXES lib lib64)
find_path(
	MATA_INCLUDE_DIR
	NAMES mata/nfa/nfa.hh REQUIRED
	NO_DEFAULT_PATH
	PATHS ${CMAKE_PREFIX_PATH}
	PATH_SUFFIXES include)
# mata's CMake package, when the revision installs one, links the dependencies libmata was built with, such as mimalloc,
# which a static libmata does not contain.
find_package(mata CONFIG QUIET NO_DEFAULT_PATH PATHS ${CMAKE_PREFIX_PATH})
if(mata_DIR AND NOT mata_FOUND)
	message(FATAL_ERROR "mata's CMake package in ${mata_DIR} failed to load: ${mata_NOT_FOUND_MESSAGE}")
endif()
if(TARGET mata::libmata)
	set(MATA_LINK mata::libmata)
else()
	set(MATA_LINK ${LIBMATA})
endif()
# bench.hh and mata_load.hh, shared with the .emp interpreter.
set(HARNESS_DIR ${CMAKE_CURRENT_SOURCE_DIR}/../harnesses/automata-program-parser/src/cpp)

# Noodler's projection reduction became an internal function in Mata#1306. Detect it in the exact source revision so
# nft-project's remove-epsilon-reduce variant compares that implementation with the older public simulation reduce().
include(CheckCXXSourceCompiles)
if(MATA_SOURCE_DIR AND MATA_INCLUDE_DIR)
	set(CMAKE_REQUIRED_INCLUDES ${MATA_INCLUDE_DIR} ${MATA_SOURCE_DIR}/src)
	set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)
	check_cxx_source_compiles(
		"#include \"nfa/bisimulation-internal.hh\"
		#include <type_traits>
		static_assert(std::is_same_v<decltype(&mata::nfa::internal::reduce_bisimulation), mata::nfa::Nfa (*)(mata::nfa::Nfa)>);
		int main() { return 0; }"
		MATA_HAS_PROJECTION_BISIMULATION)
	unset(CMAKE_TRY_COMPILE_TARGET_TYPE)
	unset(CMAKE_REQUIRED_INCLUDES)
endif()

file(GLOB programs CONFIGURE_DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/*.cc)
foreach(source ${programs})
	get_filename_component(name ${source} NAME_WE)
	add_executable(${name} ${source})
	target_include_directories(${name} PRIVATE ${MATA_INCLUDE_DIR} ${HARNESS_DIR})
	if(name STREQUAL "nft-project" AND MATA_HAS_PROJECTION_BISIMULATION)
		target_compile_definitions(${name} PRIVATE MATA_HAS_PROJECTION_BISIMULATION)
		target_include_directories(${name} PRIVATE ${MATA_SOURCE_DIR}/src)
	endif()
	target_link_libraries(${name} PRIVATE ${MATA_LINK})
endforeach()
