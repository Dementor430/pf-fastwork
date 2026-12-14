FROZEN_INFOHASHES = {
    "single-empty": (
        "4952c3ade835e749c86752fec988b9813b29547c",
        "2bc5780d1e9c3722dd3e378ef06014cf4a82087f106adbbb952731983dcc4170",
    ),
    "single-one-byte": (
        "d77a180865b35c7be35b343ade9e4d7f6c0eafe1",
        "73986a3f19dc1f34ebc331a9d7af092fcbc0a7ac8aee55823f61a0b89957e035",
    ),
    "single-under-one-block": (
        "5bbd7eb1f0c292bfb93428e32c6f7dc3c6c1a2b6",
        "b02d2ebd47768b8f0a28f04a36494229751a71fd2f58a88311d23cd09c263601",
    ),
    "single-exactly-one-block": (
        "60ed708ea89b57a77c47a3f978eaba059fb5a0f4",
        "ea2119535df358397553fe3791b484d2262561ef47b7f681a4f61e964e6bf1a9",
    ),
    "single-one-byte-over-a-block": (
        "9b56f8d5db2c41f8fb48a8da48c70816a21acc19",
        "b9e9e88848cdc2e9d224d7869dd7cad0736dbfc909bed95cc6f87beb85f6b7bf",
    ),
    "single-one-byte-under-a-piece": (
        "3a1a289bbb4834cb97eec4630d3d066e22525be0",
        "47376f65aaee51c66d3021c7961e4e5a10a9f22037f048a9665b8490480d5735",
    ),
    "single-exactly-one-piece": (
        "a6878c2a7e2d09e458439fbc41e787a04992618d",
        "f3bee9d581b3c50756a15bd28d5b28c21a2d70b60976260a7448b1147cb3fdca",
    ),
    "single-one-byte-over-a-piece": (
        "1524408846e3a70549e0fc70c972a9fef1936856",
        "7e83c42064b00fef8f7f1a345133a91aba5c94ac14b98e881b4d59f23b7365eb",
    ),
    "single-whole-pieces": (
        "21a48b30bf2d990c45f3ade0632faede870bf37f",
        "2fe3ab024bab08b99eb0514a7d46e54901d26fbd6699c4bc3dc866ab52a93de7",
    ),
    "single-not-block-aligned": (
        "19f10520bd659e6b4c3f4b8207310510762c6bc1",
        "09303aaee6aa6aa0e2562c84c031585e1faa05d46a422ad7ecd83476cad87de3",
    ),
    "single-odd-piece-count-block-aligned": (
        "1492b79077b2cb1f335009db82b37f052e2e7ea3",
        "9f4aad89d2f6507de3d93c361d24867d6f0f6f80c4f38662de2887092031f8be",
    ),
    "multi-mixed": (
        "786620208477cdc801d19cb57101b970f3b4de64",
        "4d4a64a1de121288dfe89b87f3fb36d78164c9a1852041d4198b48d5b0ae0dd4",
    ),
    "multi-mixed-through-cdn-redirect": (
        "f408610018a26f84710ceb41f693053e66910810",
        "0e8da8758b539155a3ba3fcb228c5716d29f6a1c306104adeb5486b286542f7d",
    ),
    "multi-every-boundary": (
        "70761b450099248f5953773276c9a18c3d0579e0",
        "c79ffab11b86c78bc72c36ba75d79710d66c899eb15364afcd175340c8b78741",
    ),
    "multi-piece-layers-out-of-file-order": (
        "509cd2db64ce4f9452b438dbc3f6bd490dd0ca5a",
        "b7c920d0aba9457fdec40e0884a992bb4174b5d51907ab31357b2a4be0632f87",
    ),
    "multi-url-reserved-characters": (
        "bb50f80fa63c6babbb5c3ec4b595db2e86c3aa1b",
        "8ae9a7efd59ebe53ed23aca104c2777634b5cbe550a77fc9b1e2cf27275d118c",
    ),
    "multi-single-tracker-other-repo-and-revision": (
        "5c4e1d5bcb2bd798495e20433a726e59ce3bcd61",
        "6dd0845c496a67ce3ba62a3d1fa7562bd9a958fc7c495dc5564bc98a87bbd89e",
    ),
    "multi-four-trackers": (
        "29b766fa92e430354e54b410232a10286fb743d3",
        "c6af65b5a2564e6f7048d7cdacde15b347f5e03bc1b099f245b40d45012ee058",
    ),
    "multi-equal-pads": (
        "853ffcd79d4be93bcac6af95245e60690f92bfa5",
        "57b86a199ccd28e6d5b600f0402f95b078efc76c013fd54786f5b3b504b4446f",
    ),
    "multi-all-empty": (
        "a710c6e7ee4856bf8534269c722250f0e081f920",
        "143f199b91c7148be57ee692fff977c10d3034886cccababdb7128694b00d547",
    ),
    "multi-empty-first-and-last": (
        "5f0543afda4ff6b95ffe7e51af1d396bb831b164",
        "26704bdd19c691741292f8183f9ac0b58a482210b77e131dd499d8add47ef61c",
    ),
    "multi-last-file-ends-on-piece": (
        "c414b5342b7851b950b81d69d5145e04d1435a89",
        "14e4e8a5afd851325462ca83c9824c064a5faec2ba882caec962ca3b36dee220",
    ),
    "multi-nested-paths-in-shuffled-job-order": (
        "990d11d0714dbaa80b2b3ca7e237d1e24b913a77",
        "5bf4f7be713f3472217ff256914b2b47ce5c234b9343fa0429f66bf4193db5a9",
    ),
    "span-three-blocks-and-seven-bytes": (
        "646e0597baae1dfac715486913d3f48f1bdf7c6a",
        "1da46df665485b2a4ae0abc4824333910873540b35271a2d86c6f8f2ae3f1cbe",
    ),
    "span-one-block": (
        "0fdd24afec5b647c8e2340c9b7110d4f8512c44a",
        "16e6f43dd199e80b029604fd1a4aa7620a0e48f9c61d9bae1c1e0dc41de291fb",
    ),
    "span-half-a-piece": (
        "10958bae557c2a0882f7e7a2839e01a4da401d09",
        "9175b7e5edb9a5bd812d7d715af70d37a04c7742936440df0ca9e117a565e227",
    ),
    "span-exactly-a-piece": (
        "9d5bbf665331df252c66794cf9b64f96bde4f11d",
        "255b65183efab032eb0e18d1c0eb48d06f627e0e96b3b68a411c846615c896c7",
    ),
    "span-two-pieces": (
        "365c0054ef3815a8ce6cfdf4d0c72271df963ba7",
        "57544ae55aaac885e39079157f8c62f25cb76ef2e918e09604d0aba8030e8b32",
    ),
    "span-larger-than-the-file": (
        "fcea451cfb05bb958a591091dc7ca2065d5be6df",
        "aadd73781f84004a09fdf8ce89c4cc3d142394fdbe34b974539bc718b5532960",
    ),
    "span-one-and-a-half-pieces": (
        "78772b54096e4a670acaae9cb3212f764065b5cf",
        "08d745adeb6f1c50919a2d16b9b1d1f82e0eae4929240d0c390fdc47c8d2c0f1",
    ),
    "span-a-piece-and-a-block": (
        "f9d2c55f3a4c66764eff48e579ea9ac21e696cfd",
        "3b75a0ff3539bb0cff82b38ac4392c1a3b9306a8e8de29c085bfc41d2dfe30dc",
    ),
    "span-a-piece-and-a-byte": (
        "84c2324ccd21e23f3912337d4a8f6264ec0190c2",
        "4bac99d903f7109aecda18334edf171d60c7ca5edade187deaefdee9279a6696",
    ),
    "piece-length-256-kib": (
        "8190bf36b32de321f3de29e2dfa075f4ec02904c",
        "c715726850152f405cefd1ed7ea01409d67b303bfa56b3cd856266c2849fbc4b",
    ),
    "piece-length-512-kib": (
        "af263c56353ae642cf368cefa28b27d3f1232c35",
        "bc37f2fd706d910fbccc756f26fb352e9eb857f9ef80e0a63df9b2b45d6d613e",
    ),
    "piece-length-1024-kib": (
        "b3cf790e81139ec8d0451aea9ba4e21dc39952f3",
        "c12780ae6ff3b712de3b171617f83b7640b984a8eb1108996ede97b1fe5a2b1c",
    ),
    "piece-length-2048-kib": (
        "05c6ab611b1202db11fc8745a76031a1ab24fb29",
        "e091256722dffe7148c50207f885707db9d5b176c831a5c8077aa8ef1bc5994e",
    ),
    "piece-length-4096-kib": (
        "d2a75eb67400178e8145c31a69ff8d3f243dd8c7",
        "fdb93c7dc35f2a605d0846e4ad65ae096e92e6130c65e725f92b614cb431877e",
    ),
    "piece-length-8192-kib": (
        "865373360ab7e353cbdeb1f5e20a43af61326bc4",
        "e458888aba140a9e24fe1a2330bff4f02918227cb1a3b711d1d5aa277fc59783",
    ),
    "piece-length-16384-kib": (
        "4473d428d9358d20404daac7e3a522f1d3946c16",
        "53d6a0d096d9dd094632b3ccceca604380e06c33b80222ec871049f6520f1f69",
    ),
    "piece-length-32768-kib": (
        "4ebfdd4e419c2abba20d0c421a28ce1683e71b4d",
        "60696d8dad27eb0b3dcaf5ad3e9554ec828d2e9d1136988a1982e96bf5ca6e7f",
    ),
    "piece-length-65536-kib": (
        "3178d990e55136270ec7816ac3e2bcf6f4ce6c38",
        "42b77ac8803046691be827356188f074974d2c1d6b960f619dd7784fa648b5ae",
    ),
    "piece-length-131072-kib": (
        "4c1d997ce0917ff4c7edabb216bb41f43bf13c69",
        "2a97ea4d336c70f6d55abc75c26aac406dec0b1029fbccb26a4934c77b31f050",
    ),
    "piece-length-262144-kib": (
        "d9a54acd60a01e85f9a0fd050423300a6c7349b0",
        "241ac1d206e1ba1f1fbe05d44a5573fa234d94dad8b78b0c716e8c8be79f033e",
    ),
}
