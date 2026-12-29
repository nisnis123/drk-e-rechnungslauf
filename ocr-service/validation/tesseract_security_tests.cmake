# Keep the regression suites for the five former backports in the release build.
# Training utilities and their unrelated test fixtures are not needed.
find_package(GTest REQUIRED)
enable_testing()
foreach(name normproto fullyconnected genericvector unicharset_load intproto intproto_addclass)
    add_executable(${name}_security_test unittest/${name}_test.cc)
    # Upstream's shared test header declares unused training helpers. For
    # static linking use its regular export declarations, without requiring
    # generated DLL export headers for the unbuilt training utilities.
    target_compile_options(${name}_security_test PRIVATE -UCMAKE_BUILD)
    target_compile_definitions(${name}_security_test PRIVATE TESS_UNICHARSET_TRAINING_API=)
    target_include_directories(${name}_security_test PRIVATE
        ${CMAKE_SOURCE_DIR}/src/ccutil ${CMAKE_SOURCE_DIR}/src/ccstruct
        ${CMAKE_SOURCE_DIR}/src/classify ${CMAKE_SOURCE_DIR}/src/ccmain
        ${CMAKE_SOURCE_DIR}/src/lstm ${CMAKE_SOURCE_DIR}/src/dict
        ${CMAKE_SOURCE_DIR}/src/wordrec ${CMAKE_SOURCE_DIR}/src/viewer
        ${CMAKE_SOURCE_DIR}/src/training/unicharset)
    target_link_libraries(${name}_security_test PRIVATE libtesseract GTest::gtest_main)
    add_test(NAME ${name}_security_test COMMAND ${name}_security_test)
endforeach()
