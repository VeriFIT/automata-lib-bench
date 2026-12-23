// Projection of an NFT onto one of its levels, and the reduction of the language this gives.
//
// usage: nft-project --keep=0|1 [--then=none|reduce|minimize|remove-epsilon-reduce] <nft.mata>
//   --keep  project_to(T, level): 0 gives the domain (the inputs), 1 the range (the outputs)
//   --then  done to the NFA of that language: nothing, nfa::reduce(), nfa::minimize(), or Noodler's
//           projection, epsilon-removal and projection-reduction sequence
//   --report-input=yes  report the input size and useful-state count before measuring the projection
#include <algorithm>
#include <stdexcept>
#include <string>
#include <vector>

#include <mata/nfa/nfa.hh>
#include <mata/nft/nft.hh>

#ifdef MATA_HAS_PROJECTION_BISIMULATION
	#include "nfa/bisimulation-internal.hh"
#endif

#include "nft.hh"
#include "utils/args.hh"
#include "utils/bench.hh"

using mata::nfa::Nfa;

int main(int argc, char** argv) try {
	bench::Args args{argc, argv};
	const std::string keep{args.option("keep", "")};
	const std::string then{args.option("then", "none")};
	const std::string report_input{args.option("report-input", "no")};
	args.done();
	if (keep != "0" && keep != "1") { throw std::invalid_argument("--keep=0|1 is required, not '" + keep + "'"); }
	if (then != "none" && then != "reduce" && then != "minimize" && then != "remove-epsilon-reduce") {
		throw std::invalid_argument("unknown --then=" + then);
	}
	if (report_input != "no" && report_input != "yes") {
		throw std::invalid_argument("unknown --report-input=" + report_input);
	}

	const mata::nft::Nft nft{bench::load_nfts(args, 1, 1)[0]};
	if (report_input == "yes") {
		bench::report("input_states", nft.num_of_states());
		bench::report("input_useful_states", std::ranges::count(nft.get_useful_states(), true));
	}
	Nfa language{bench::measure_auto("projection", [&] {
		return mata::nft::project_to(nft, static_cast<mata::nft::Level>(std::stoul(keep))).to_nfa_move();
	})};
	if (then == "remove-epsilon-reduce") {
		language = bench::measure_auto("remove-epsilon", [&] { return mata::nfa::remove_epsilon(language); });
	}
	if (then == "reduce" || then == "remove-epsilon-reduce") {
		language = bench::measure_auto("reduce", [&] {
#ifdef MATA_HAS_PROJECTION_BISIMULATION
			if (then == "remove-epsilon-reduce") { return mata::nfa::internal::reduce_bisimulation(language); }
#endif
			return mata::nfa::reduce(language);
		});
	} else if (then == "minimize") {
		language = bench::measure_auto("minimize", [&] { return mata::nfa::minimize(language); });
	}
	bench::report_result(language);
} catch (const std::exception& error) { return bench::fail(error); }
