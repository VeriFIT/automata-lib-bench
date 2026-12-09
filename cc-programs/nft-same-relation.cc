// Whether the NFTs of a file, paired up in file order, accept the same relation, as far as it can be decided: the
// results of the same operation computed by two libraries, as the NFT interpreters write them with '--dump'
// (scripts/nft-crosscheck.py). Not timed.
//
// The equivalence of transducers is undecidable, so for each pair (a, b) the program checks that
//   - the domains are equal and the ranges are equal (as NFAs without epsilon), and
//   - for the first --words words w of the domain, of length --length at most, the images of w are equal.
// For identity transducers, the form of a language, the first check alone is complete. 'result' is whether every pair
// passed; a failed check is printed as 'mismatch: <pair> <check>'.
//
// usage: nft-same-relation [--words=N] [--length=L] <pairs.mata>
#include <cstddef>
#include <iostream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include <mata/nfa/nfa.hh>
#include <mata/nft/nft.hh>

#include "nft.hh"
#include "utils/args.hh"
#include "utils/bench.hh"

using mata::nfa::Nfa;
using mata::nft::Nft;

namespace {

Nfa without_epsilon(Nfa&& nfa) {
	nfa.remove_epsilon();
	return std::move(nfa);
}

Nfa tape(const Nft& nft, mata::nft::Level level) {
	return without_epsilon(mata::nft::project_to(nft, level).to_nfa_move());
}

Nfa image(const Nft& nft, const mata::Word& word) { return without_epsilon(nft.apply(word, 0).to_nfa_move()); }

} // namespace

int main(int argc, char** argv) try {
	bench::Args args{argc, argv};
	const size_t num_of_words{std::stoul(args.option("words", "20"))};
	const size_t max_length{std::stoul(args.option("length", "8"))};
	args.done();

	const std::vector<Nft> nfts{bench::load_nfts(args, 2)};
	if (nfts.size() % 2 != 0) { throw std::invalid_argument("an odd number of NFTs"); }
	bool same{true};
	const auto check = [&](size_t pair, const std::string& what, const Nfa& lhs, const Nfa& rhs) {
		if (!mata::nfa::are_equivalent(lhs, rhs)) {
			std::cout << "mismatch: " << pair << ' ' << what << '\n';
			same = false;
			return false;
		}
		return true;
	};
	for (size_t i{0}; i < nfts.size(); i += 2) {
		const Nft& lhs{nfts[i]};
		const Nft& rhs{nfts[i + 1]};
		const size_t pair{i / 2};
		const Nfa domain{tape(lhs, 0)};
		if (!check(pair, "domain", domain, tape(rhs, 0)) || !check(pair, "range", tape(lhs, 1), tape(rhs, 1))) {
			continue;
		}
		size_t taken{0};
		for (const mata::Word& word : domain.get_words_lazy(max_length)) {
			if (taken++ == num_of_words) { break; }
			if (!check(pair, "image", image(lhs, word), image(rhs, word))) { break; }
		}
	}
	bench::report("result", same);
} catch (const std::exception& error) { return bench::fail(error); }
