# xm-llama-score (xm_llama_score.cpp): the XM scorer on llama.cpp. Out-of-tree build against a llama.cpp source
# tree with static libraries, so that the executable's sha256 (XM_BINARY_SHA256) covers the engine:
#   cmake -S tools/xm/llama -B BUILD -DLLAMA_SRC=/path/to/llama.cpp -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=89 -DCMAKE_BUILD_TYPE=Release
#   cmake --build BUILD -j 12 --target xm-llama-score
cmake_minimum_required(VERSION 3.18)
project(xm_llama_score C CXX)

set(LLAMA_SRC "" CACHE PATH "llama.cpp source tree")
if(NOT EXISTS "${LLAMA_SRC}/include/llama.h")
    message(FATAL_ERROR "set LLAMA_SRC to a llama.cpp source tree")
endif()

set(BUILD_SHARED_LIBS OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_COMMON ON CACHE BOOL "" FORCE)
foreach(o LLAMA_BUILD_TESTS LLAMA_BUILD_TOOLS LLAMA_BUILD_EXAMPLES LLAMA_BUILD_SERVER LLAMA_BUILD_APP LLAMA_BUILD_UI LLAMA_OPENSSL LLAMA_LLGUIDANCE)
    set(${o} OFF CACHE BOOL "" FORCE)
endforeach()
add_subdirectory("${LLAMA_SRC}" llama EXCLUDE_FROM_ALL)

add_executable(xm-llama-score xm_llama_score.cpp)
target_link_libraries(xm-llama-score PRIVATE llama-common llama)
target_compile_features(xm-llama-score PRIVATE cxx_std_17)
