// The operations of suites/data-structures.toml that data-structure-ops.cc leaves out: literal replacement,
// noodlification, epsilon removal, NFT products and interval NFAs.
#include <mata/applications/strings.hh>
#include <mata/nfa/algorithms.hh>
#include <mata/nfaintv/nfaintv.hh>
#include <mata/nft/algorithms.hh>
#include <mata/nft/nft.hh>

#include <cstdint>
#include <set>
#include <stdexcept>
#include <string>
#include <utility>

#include "nft.hh"
#include "utils/args.hh"
#include "utils/bench.hh"
#include "utils/mata_load.hh"

using mata::Symbol;
using mata::Word;
using mata::nfa::Nfa;
using mata::nft::Nft;

namespace {

Word word_of(const std::string& text) { return Word{text.begin(), text.end()}; }

void replace_ops(bench::Args& args) {
	const Word pattern{word_of(args.option("pattern", ""))};
	const Word replacement{word_of(args.option("replacement", ""))};
	const Word input{word_of(args.option("input", ""))};
	const mata::EnumAlphabet alphabet{mata::utils::OrdVector<Symbol>{word_of(args.option("alphabet", ""))}};
	args.done();
	Nft relation{bench::measure_auto("replace_literal", [&] {
		return mata::applications::strings::replace::replace_reluctant_literal(pattern, replacement, &alphabet);
	})};
	bench::report("states", relation.num_of_states());
	bench::report("transitions", relation.delta.num_of_transitions());
	const Nfa image{bench::measure_auto("replace_apply", [&] { return relation.apply(input).to_nfa_move(); })};
	bench::report("image_states", image.num_of_states());
}

void noodle_ops(std::vector<Nfa> automata, const bool intervals) {
	const std::set<Symbol> epsilons{244, 245, 246, 247};
	for (const Nfa& aut : automata) {
		if (!intervals) {
			const auto [segments, counters]{bench::measure_auto("noodlify", [&] {
				for (const auto& noodle : mata::applications::strings::seg_nfa::noodlify_mult_eps_lazy(aut, epsilons)) {
					size_t count{0};
					for (const auto& [segment, counts] : noodle) { count += counts.size(); }
					return std::pair{noodle.size(), count};
				}
				return std::pair<size_t, size_t>{0, 0};
			})};
			bench::report("segments", segments);
			bench::report("counters", counters);
			continue;
		}
		const mata::nfaintv::NfaIntv intv{mata::nfaintv::NfaIntv::from_nfa(aut)};
		const auto noodles{bench::measure_auto("noodlify_intv", [&] {
			mata::nfaintv::NfaIntv lhs_aut{intv};
			std::vector<std::reference_wrapper<mata::nfaintv::NfaIntv>> lhs{lhs_aut};
			return mata::applications::strings::seg_nfaintv::noodlify_for_equation(lhs, intv);
		})};
		bench::report("noodles", noodles.size());
	}
}

void nfa_ops(std::vector<Nfa> automata, const bool inclusion) {
	if (inclusion && automata.size() >= 2) {
		const bool included{bench::measure_auto("inclusion", [&] {
			return mata::nfa::is_included(automata[0], automata[1]);
		})};
		bench::report("included", included);
	}
	for (const Nfa& aut : automata) {
		const Nfa without_epsilon{bench::measure_auto("remove_epsilon", [&] {
			return mata::nfa::remove_epsilon(aut);
		})};
		bench::report("states", without_epsilon.num_of_states());
	}
}

void nft_ops(std::vector<Nft> nfts) {
	if (nfts.size() >= 2) {
		const Nft composed{bench::measure_auto("compose", [&] { return mata::nft::compose(nfts[0], nfts[1]); })};
		bench::report("composed_states", composed.num_of_states());
		const bool empty{bench::measure_auto("product_empty", [&] {
			return mata::nft::intersection(nfts[0], nfts[1]).is_lang_empty();
		})};
		bench::report("empty", empty);
	}
	const Nft& aut{nfts.front()};
	const mata::EnumAlphabet alphabet{aut.delta.get_used_symbols()};
	const Nft complemented{bench::measure_auto("complement", [&] { return mata::nft::complement(aut, alphabet); })};
	bench::report("complement_states", complemented.num_of_states());
	const bool universal{bench::measure_auto("universal", [&] { return aut.is_universal(alphabet); })};
	bench::report("is_universal", universal);
}

void interval_ops(const std::vector<Nfa>& automata) {
	std::vector<mata::nfaintv::NfaIntv> intervals;
	for (const Nfa& aut : automata) { intervals.push_back(mata::nfaintv::NfaIntv::from_nfa(aut)); }
	if (intervals.size() >= 2) {
		const auto product{bench::measure_auto("interval_product", [&] {
			return mata::nfaintv::intersection(intervals[0], intervals[1]);
		})};
		bench::report("product_states", product.num_of_states());
	}
	for (const auto& aut : intervals) {
		const auto without_epsilon{bench::measure_auto("interval_remove_epsilon", [&] {
			return mata::nfaintv::remove_epsilon(aut);
		})};
		bench::report("states", without_epsilon.num_of_states());
	}
}

} // namespace

int main(int argc, char** argv) try {
	bench::Args args{argc, argv};
	const std::string kind{args.option("kind", "")};
	if (kind == "replace") {
		replace_ops(args);
		return 0;
	}
	args.done();
	if (kind == "noodlify") {
		noodle_ops(bench::load_nfas(args.files), false);
		return 0;
	}
	if (kind == "noodlify-intv") {
		noodle_ops(bench::load_nfas(args.files), true);
		return 0;
	}
	if (kind == "nfa-inclusion") {
		nfa_ops(bench::load_nfas(args.files), true);
		return 0;
	}
	if (kind == "nfa-epsilon") {
		nfa_ops(bench::load_nfas(args.files), false);
		return 0;
	}
	if (kind == "nft") {
		nft_ops(bench::load_nfts(args, 1));
		return 0;
	}
	if (kind == "interval") {
		interval_ops(bench::load_nfas(args.files));
		return 0;
	}
	throw std::invalid_argument("unknown --kind=" + kind);
} catch (const std::exception& error) { return bench::fail(error); }
