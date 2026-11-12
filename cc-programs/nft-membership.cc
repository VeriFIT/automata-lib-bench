// Membership of explicit words in the levels of an NFT.
//
// usage: nft-membership [--jump=repeat-symbol|no-jump] [--cycles=yes|no|auto] [--batch=yes|no]
//                       [--prefix=no|yes] <nft.mata> <levels>
//        nft-membership [--jump=repeat-symbol|no-jump] [--cycles=yes|no|auto] [--batch=yes|no]
//                       [--prefix=no|yes] --derive=accept <nft.mata>
//   <levels> is one comma-separated decimal-symbol word per NFT level, separated by '|'; an empty level word is
//   allowed. Special symbols retain their numeric Mata representation: EPSILON is 4294967295 and DONT_CARE
//   4294967294. Extraction of a language witness is not part of the membership operation.
#include <charconv>
#include <exception>
#include <ranges>
#include <stdexcept>
#include <string>
#include <string_view>
#include <system_error>
#include <vector>

#include <mata/nft/nft.hh>

#include "nft.hh"
#include "utils/args.hh"
#include "utils/bench.hh"

namespace {

mata::Word parse_level_word(const std::string_view encoded) {
	mata::Word word{};
	if (encoded.empty()) { return word; }
	for (const auto number : std::views::split(encoded, ',')) {
		mata::Symbol symbol{};
		const auto [end, error] = std::from_chars(number.data(), number.data() + number.size(), symbol);
		if (error != std::errc{} || end != number.data() + number.size()) {
			throw std::invalid_argument(
				"invalid decimal symbol in level word: " + std::string{number.begin(), number.end()}
			);
		}
		word.push_back(symbol);
	}
	return word;
}

std::vector<mata::Word> parse_level_words(const std::string_view encoded) {
	std::vector<mata::Word> words{};
	for (const auto level_word : std::views::split(encoded, '|')) {
		words.push_back(parse_level_word(std::string_view{level_word}));
	}
	return words;
}

bool parse_boolean(const std::string& value, const std::string& option) {
	if (value == "yes") { return true; }
	if (value == "no") { return false; }
	throw std::invalid_argument("--" + option + "=yes|no is required, not '" + value + "'");
}

std::vector<mata::Word> witness_by_levels(const mata::nft::Nft& nft, const mata::nft::JumpMode jump_mode) {
	mata::nfa::Run witness{};
	if (nft.is_lang_empty(&witness)) { throw std::invalid_argument("--derive=accept requires a nonempty language"); }
	auto [word, found]{nft.get_word_for_path(witness)};
	if (!found) { throw std::invalid_argument("could not extract the accepting path's word"); }
	// Nft epsilon transitions do not consume a tape symbol; only the NFA-shaped witness includes literal EPSILON.
	std::erase(word.word, mata::nft::EPSILON);
	const std::vector<mata::Word> words{nft.mk_level_word_from_word(word.word)};
	if (!nft.is_in_lang_by_levels(words, false, jump_mode, true)) {
		throw std::invalid_argument("the derived accepting word was not accepted by the general membership search");
	}
	return words;
}

} // namespace

int main(int argc, char** argv) try {
	bench::Args args{argc, argv};
	const std::string jump{args.option("jump", "repeat-symbol")};
	const std::string epsilon_cycles{args.option("cycles", "no")};
	if (epsilon_cycles != "yes" && epsilon_cycles != "no" && epsilon_cycles != "auto") {
		throw std::invalid_argument("--cycles=yes|no|auto is required, not '" + epsilon_cycles + "'");
	}
	const bool match_prefix{parse_boolean(args.option("prefix", "no"), "prefix")};
	const bool derive_accepting{args.flag("derive")};
	const bool batch{parse_boolean(args.option("batch", "yes"), "batch")};
	args.done();

	mata::nft::JumpMode jump_mode{mata::nft::JumpMode::RepeatSymbol};
	if (jump == "no-jump") {
		jump_mode = mata::nft::JumpMode::NoJump;
	} else if (jump != "repeat-symbol") {
		throw std::invalid_argument("unknown --jump=" + jump);
	}
	if ((derive_accepting && args.files.size() != 1) || (!derive_accepting && args.files.size() != 2)) {
		throw std::invalid_argument("expected one NFT and one explicit level-word, or --derive=accept and one NFT");
	}
	std::vector<mata::Word> level_words{};
	if (!derive_accepting) {
		level_words = parse_level_words(args.files.back());
		args.files.pop_back();
	}
	const std::vector<mata::nft::Nft> nfts{bench::load_nfts(args, 1, 1)};
	const mata::nft::Nft& nft{nfts[0]};
	const bool has_epsilon_cycles{
		epsilon_cycles == "auto" ? mata::nft::has_epsilon_cycle(nft) : parse_boolean(epsilon_cycles, "cycles")
	};
	if (derive_accepting) {
		level_words = bench::measure("witness_extraction", [&] { return witness_by_levels(nft, jump_mode); });
	}
	if (level_words.size() != nft.levels.num_of_levels) {
		throw std::invalid_argument("the query does not have one word per NFT level");
	}

	const auto membership{[&] {
		return nft.is_in_lang_by_levels(level_words, match_prefix, jump_mode, has_epsilon_cycles);
	}};
	const bool result{batch ? bench::measure_auto("membership", membership) : bench::measure("operation", membership)};
	bench::report("result", result);
} catch (const std::exception& error) { return bench::fail(error); }
