// Operations whose cost is mostly mata's state sets, posts and deltas, each timed on its own
// (suites/data-structures.toml): NFA set operations, chain emptiness of NFTs, ranked tree automata.
#include <mata/applications/strings.hh>
#include <mata/nfa/algorithms.hh>
#include <mata/nft/chain.hh>
#include <mata/ta/inclusion.hh>
#include <mata/ta/simulation.hh>
#include <mata/ta/ta.hh>

#include <stdexcept>
#include <string>

#include "nft.hh"
#include "utils/args.hh"
#include "utils/bench.hh"
#include "utils/mata_load.hh"

using mata::State;
using mata::Symbol;
using mata::nfa::Nfa;
using mata::nft::Nft;

namespace {

std::vector<Nfa> generate_ta(size_t seed) {
	constexpr State leaves{24};
	constexpr Symbol f{30};
	mata::ta::Ta smaller{2};
	mata::ta::Ta bigger{leaves + 2};
	smaller.final.insert(1);
	bigger.final.insert(leaves);
	for (State i{0}; i < leaves; ++i) {
		smaller.add_transition(i, 0);
		bigger.add_transition(i, i);
	}
	smaller.add_transition(f, std::vector<State>{0, 0}, 1);
	for (State left{0}; left < leaves; ++left) {
		for (State right{0}; right < leaves; ++right) {
			bigger.add_transition(f, {left, right}, leaves);
			bigger.add_transition(f, {left, right}, leaves + 1);
		}
	}
	bigger.final.insert(leaves + 1);
	const auto operation = seed % 4;
	const char* operation_names[]{"ta_determinize", "ta_inclusion", "ta_evaluate", "ta_simulation"};
	Nfa result{bench::measure_auto(operation_names[operation], [&] {
		if (operation == 0) { return Nfa{bigger.determinize().num_of_states()}; }
		if (operation == 1) { return Nfa{mata::ta::is_included(smaller, bigger) ? 1 : 0}; }
		if (operation == 2) {
			mata::ta::Tree tree{f, {mata::ta::Tree{7}, mata::ta::Tree{9}}};
			return Nfa{bigger.evaluate(tree).size()};
		}
		const auto relation{mata::ta::compute_simulation(bigger, mata::ta::SimulationDirection::Downward)};
		return Nfa{relation.size()};
	})};
	bench::report("states", result.num_of_states());
	return {result};
}

void chain_ops(std::vector<Nft> nfts) {
	const bool empty{bench::measure_auto("chain_empty", [&] { return mata::nft::is_compose_chain_lang_empty(nfts); })};
	bench::report("result", empty);
	const bool complete{bench::measure_auto("complete", [&] {
		const mata::utils::OrdVector<Symbol> symbols{nfts.front().delta.get_used_symbols()};
		return nfts.front().is_complete(symbols);
	})};
	bench::report("is_complete", complete);
}

void nfa_ops(std::vector<Nfa> automata) {
	if (automata.size() >= 2) {
		bench::measure_auto("intersection_empty", [&] {
			return mata::nfa::is_intersection_empty(automata[0], automata[1]);
		});
	}
	const Nfa& aut{automata.front()};
	const auto symbols{aut.delta.get_used_symbols()};
	const auto targets{bench::measure_auto("union_post", [&] {
		mata::StateSet result{};
		for (State s{0}; s < aut.num_of_states(); ++s) {
			for (const Symbol symbol : symbols) { result.insert(aut.post(s, symbol)); }
		}
		return result;
	})};
	bench::report("targets", targets.size());
	for (const bool prefix : {false, true}) {
		const auto word_range{aut.get_words(2)};
		const std::vector<mata::Word> words{word_range.begin(), word_range.end()};
		// Without words the loop calls no library code; timing it measures only the harness's own code layout.
		if (words.empty()) {
			bench::report("accepted", false);
			continue;
		}
		const bool accepted{bench::measure_auto("membership", [&] {
			bool result{false};
			for (const mata::Word& word : words) { result ^= aut.is_in_lang(word, false, prefix); }
			return result;
		})};
		bench::report("accepted", accepted);
	}
	const auto collapsed{bench::measure_auto("collapse", [&] { return mata::nfa::collapse_by_length(aut, 3); })};
	bench::report("collapsed_states", collapsed.num_of_states());
	const auto predicates{bench::measure_auto("predicate_collapse", [&] {
		return mata::nfa::collapse_by_predicates(aut, {aut});
	})};
	bench::report("predicate_states", predicates.num_of_states());
	const auto shortest{bench::measure_auto("shortest_words", [&] {
		return mata::applications::strings::get_shortest_words(aut);
	})};
	bench::report("shortest_count", shortest.size());
}

} // namespace

int main(int argc, char** argv) try {
	bench::Args args{argc, argv};
	const std::string kind{args.option("kind", "nfa")};
	const size_t seed{static_cast<size_t>(std::stoull(args.option("seed", "0")))};
	args.done();
	if (kind == "ta") {
		generate_ta(seed);
		return 0;
	}
	if (kind == "chain") {
		std::vector<Nft> chain{bench::load_nfts(args, 2)};
		chain_ops(std::move(chain));
		return 0;
	}
	nfa_ops(bench::load_nfas(args.files));
} catch (const std::exception& error) { return bench::fail(error); }
