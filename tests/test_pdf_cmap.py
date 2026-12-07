import unittest

from pdf_cmap import CMapSyntaxError, parse_tounicode_cmap


class ToUnicodeCMapTests(unittest.TestCase):
    def test_parses_bfchar_and_bfrange_with_standard_prolog(self):
        cmap = (
            b"/CIDInit /ProcSet findresource begin\n"
            b"12 dict begin\nbegincmap\n"
            b"/CIDSystemInfo 3 dict dup begin\n"
            b"/Registry (Adobe) def /Ordering (UCS) def /Supplement 0 def\n"
            b"end def\n"
            b"1 begincodespacerange <00> <FF> endcodespacerange\n"
            b"2 beginbfchar <01> <0041> <02> <03A9> endbfchar\n"
            b"1 beginbfrange <10> <12> <0061> endbfrange\n"
            b"endcmap\nCMapName currentdict /CMap defineresource pop\nend end"
        )
        report = parse_tounicode_cmap(cmap)
        self.assertTrue(report["validated"])
        self.assertEqual(report["mapping_count"], 5)
        self.assertEqual(report["mappings"]["01"], "A")
        self.assertEqual(report["mappings"]["02"], "Ω")
        self.assertEqual(report["mappings"]["10"], "a")
        self.assertEqual(report["mappings"]["11"], "b")
        self.assertEqual(report["mappings"]["12"], "c")

    def test_tokenizes_escaped_parentheses_in_prolog_strings(self):
        cmap = (
            b"begincmap /Comment (escaped \) parenthesis and \\ slash) def "
            b"1 begincodespacerange <00> <FF> endcodespacerange endcmap"
        )
        self.assertTrue(parse_tounicode_cmap(cmap)["validated"])

    def test_parses_bfrange_destination_array_and_surrogate_pair(self):
        cmap = (
            b"begincmap\n1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
            b"1 beginbfrange <0001> <0002> [<D83DDE00> <0062>] endbfrange\n"
            b"endcmap"
        )
        result = parse_tounicode_cmap(cmap)
        self.assertEqual(result["mappings"]["0001"], "😀")
        self.assertEqual(result["mappings"]["0002"], "b")

    def test_rejects_duplicate_mappings_and_bad_utf16(self):
        fixtures = (
            b"begincmap 1 begincodespacerange <00> <FF> endcodespacerange "
            b"2 beginbfchar <01> <0041> <01> <0042> endbfchar endcmap",
            b"begincmap 1 begincodespacerange <00> <FF> endcodespacerange "
            b"1 beginbfchar <01> <D800> endbfchar endcmap",
        )
        for fixture in fixtures:
            with self.subTest(fixture=fixture):
                with self.assertRaises(CMapSyntaxError):
                    parse_tounicode_cmap(fixture)

    def test_rejects_usecmap_and_unimplemented_sections(self):
        for fragment in (b"/Base usecmap", b"1 beginnotdefchar <01> <0001> endnotdefchar"):
            fixture = (
                b"begincmap 1 begincodespacerange <00> <FF> endcodespacerange "
                + fragment + b" endcmap"
            )
            with self.subTest(fragment=fragment):
                with self.assertRaises(CMapSyntaxError):
                    parse_tounicode_cmap(fixture)

    def test_rejects_overlapping_codespaces_and_out_of_space_mapping(self):
        fixtures = (
            b"begincmap 2 begincodespacerange <00> <7F> <40> <FF> "
            b"endcodespacerange endcmap",
            b"begincmap 1 begincodespacerange <00> <7F> endcodespacerange "
            b"1 beginbfchar <80> <0041> endbfchar endcmap",
            b"begincmap 2 begincodespacerange <00> <FF> <0000> <FFFF> "
            b"endcodespacerange endcmap",
            b"begincmap 2 begincodespacerange <10> <1F> <2000> <20FF> "
            b"endcodespacerange endcmap",
        )
        for fixture in fixtures:
            with self.subTest(fixture=fixture):
                with self.assertRaises(CMapSyntaxError):
                    parse_tounicode_cmap(fixture)

    def test_rejects_bfrange_destination_overflow(self):
        fixture = (
            b"begincmap 1 begincodespacerange <00> <FF> endcodespacerange "
            b"1 beginbfrange <01> <02> <FFFF> endbfrange endcmap"
        )
        with self.assertRaises(CMapSyntaxError):
            parse_tounicode_cmap(fixture)

    def test_rejects_malformed_section_lengths_and_invalid_input(self):
        fixtures = (
            b"begincmap 1 begincodespacerange <00> endcodespacerange endcmap",
            b"begincmap 1 begincodespacerange <00> <FF> endcodespacerange "
            b"1 beginbfrange <01> <03> [<0041>] endbfrange endcmap",
            b"begincmap 1 begincodespacerange <00> <FF> endcodespacerange "
            b"1 beginbfchar <01> <0041> endbfrange endcmap",
        )
        for fixture in fixtures:
            with self.subTest(fixture=fixture):
                with self.assertRaises(CMapSyntaxError):
                    parse_tounicode_cmap(fixture)
        with self.assertRaises(TypeError):
            parse_tounicode_cmap("begincmap endcmap")


if __name__ == "__main__":
    unittest.main()
